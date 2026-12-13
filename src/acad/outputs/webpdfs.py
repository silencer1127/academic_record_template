"""Web PDFs: the file behind each paper's PDF icon, ready for the website.

For every published paper, `acad.webcopy` decides what the icon opens. A hosted file is
  1. copied from files/<ID>/,
  2. given the notice if it is a green author.pdf (a banner on page 1, a footer on every page,
     both with the DOI as a link; the venue's `notice` can set the banner's wording),
  3. compressed with ghostscript, and
  4. written to build/web/pdfs/<ID>.pdf.
build/web/pdfs.json (the manifest) records, per paper, the hosted file or the link the icon
opens, and when an embargo ends. A file is only rebuilt when its source, the notice or the
settings change; files no longer hosted are removed.

Compression (images only; text and drawings stay vector, the page size is kept):
  lead papers (you are first, co-first, last or co-last author)
      300 dpi, JPEG quality 90; kept whatever the size; the original is used if this saves
      less than 10%
  other papers
      200 dpi, JPEG quality 85; if the result is over 5 MB, 150 dpi and quality 80 (never
      lower); the original is used if this saves less than 5%
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from acad.db import Database
from acad.files import present_variants
from acad.models.publication import Publication
from acad.venues import find
from acad.webcopy import Need, WebPdf, embargo_ending, web_pdf
from acad.writers import typst_escape, typst_string

VERSION = 1  # bump to rebuild every file after a change to the notice or the pipeline
PREPRINT_VERSION = 1  # bump to rebuild only the preprint copies
MB = 1_000_000


# ---------------------------------------------------------------------------------------------
# compression
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Preset:
    dpi: int  # colour, grey and black-and-white images
    quality: int  # JPEG quality, 0-100 (IJG scale)
    chroma: bool = False  # subsample colour (2x2): smaller, slightly softer colour edges

    @property
    def label(self) -> str:
        return f"{self.dpi} dpi, q{self.quality}"


@dataclass(frozen=True)
class Policy:
    name: str
    presets: tuple[Preset, ...]  # tried in order while the result is over `cap`
    cap: int | None  # bytes
    min_saving: float  # below this the original is used

    @property
    def key(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


LEAD = Policy("lead", (Preset(300, 90),), cap=None, min_saving=0.10)
OTHER = Policy("other", (Preset(200, 85, chroma=True), Preset(150, 80, chroma=True)),
               cap=5 * MB, min_saving=0.05)


def is_lead(db: Database, pub: Publication) -> bool:
    """You are first, co-first, last or co-last (co-senior) author."""
    last = len(pub.authors) - 1
    return any(db.is_me(a) and (i in (0, last) or a.equal in ("first", "senior"))
               for i, a in enumerate(pub.authors))


def qfactor(quality: int) -> float:
    """Ghostscript's DCT QFactor for an IJG JPEG quality (50 = the standard tables = 1.0)."""
    quality = min(max(quality, 1), 100)
    return (200 - 2 * quality) / 100 if quality >= 50 else 50 / quality


def gs_command(gs: str, preset: Preset, src: Path, dst: Path) -> list[str]:
    color = "[2 1 1 2]" if preset.chroma else "[1 1 1 1]"
    q = f"/QFactor {qfactor(preset.quality):.2f} /Blend 1"
    params = (f"<< /ColorACSImageDict << {q} /HSamples {color} /VSamples {color} >> "
              f"/GrayACSImageDict << {q} /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> >> "
              f"setdistillerparams")
    dpi = preset.dpi
    return [gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.7", "-dAutoRotatePages=/None",
            "-dColorConversionStrategy=/LeaveColorUnchanged", "-dDoThumbnails=false",
            "-dEmbedAllFonts=true", "-dSubsetFonts=true", "-dDetectDuplicateImages=true",
            "-dDownsampleColorImages=true", "-dColorImageDownsampleType=/Bicubic",
            f"-dColorImageResolution={dpi}",
            "-dDownsampleGrayImages=true", "-dGrayImageDownsampleType=/Bicubic",
            f"-dGrayImageResolution={dpi}",
            "-dDownsampleMonoImages=true", f"-dMonoImageResolution={dpi}",
            f"-sOutputFile={dst}", "-c", params, "-f", str(src)]


Compressor = Callable[[Preset, Path, Path], None]


def ghostscript(gs: str) -> Compressor:
    def run(preset: Preset, src: Path, dst: Path) -> None:
        result = subprocess.run(gs_command(gs, preset, src, dst), capture_output=True,
                                text=True)
        if result.returncode != 0 or not dst.is_file():
            raise RuntimeError(f"ghostscript failed: {(result.stderr or '').strip()[:300]}")
    return run


def compress(src: Path, dst: Path, policy: Policy, run: Compressor) -> str:
    """Write the smaller copy of `src` to `dst`; returns what was used ("200 dpi, q85" or
    "original")."""
    original = src.stat().st_size
    best: tuple[Path, Preset] | None = None
    with tempfile.TemporaryDirectory() as tmp:
        for i, preset in enumerate(policy.presets):
            out = Path(tmp) / f"{i}.pdf"
            run(preset, src, out)
            if not same_pages(src, out):
                raise RuntimeError("ghostscript changed the page count")
            best = (out, preset)
            if policy.cap is None or out.stat().st_size <= policy.cap:
                break
        if best and best[0].stat().st_size <= original * (1 - policy.min_saving):
            shutil.copyfile(best[0], dst)
            return best[1].label
    shutil.copyfile(src, dst)
    return "original"


def same_pages(a: Path, b: Path) -> bool:
    from pypdf import PdfReader

    return len(PdfReader(a).pages) == len(PdfReader(b).pages)


# ---------------------------------------------------------------------------------------------
# the notice on green author copies
# ---------------------------------------------------------------------------------------------

BANNER = 40.0  # points taken from the top of page 1
MARGIN = 36.0
FONT = "TeX Gyre Heros"


@dataclass
class Notice:
    banner: str  # Typst markup
    footer: str  # Typst markup
    plain: str  # for the manifest and the report


def notice(db: Database, pub: Publication, preprint: bool = False) -> Notice | None:
    """`preprint`: author.pdf is the server's preprint (its stamp removed), labelled as such
    rather than as the accepted manuscript; the venue's wording is not used for it."""
    if not pub.ids.doi:
        return None
    url = f"https://doi.org/{pub.ids.doi}"
    link = f"#link({typst_string(url)})[{typst_escape(url)}]"
    short = f"#link({typst_string(url)})[{typst_escape('doi.org/' + pub.ids.doi)}]"
    venue_name = (pub.journal or pub.proceedings or pub.event)
    journal = venue_name.name if venue_name else ""
    year = str(pub.year or "")
    venue = find(db, pub)
    label = "Author's version (preprint)" if preprint else "Accepted manuscript"
    if venue and venue.notice and not preprint:  # the publisher's wording; {doi} becomes the link
        fields = {"journal": journal, "year": year, "publisher": pub.publisher or ""}
        parts = [p.format(**fields) for p in venue.notice.split("{doi}")]
        banner = link.join(typst_escape(p) for p in parts)
        plain = url.join(parts)
    else:
        where = journal
        loc = pub.pages or pub.article_number
        if pub.volume and loc:
            where += f" {pub.volume}:{loc}"
        elif pub.volume:
            where += f" {pub.volume}"
        where += f" ({year})" if year else ""
        owner = f" © {year} {pub.publisher}." if pub.publisher and year else ""
        banner = (f"*{label}.* Published in _{typst_escape(where)}_. "
                  f"Final version: {link}.{typst_escape(owner)}")
        plain = f"{label}. Published in {where}. Final version: {url}.{owner}"
    return Notice(banner, f"{label} · {short}", plain)


def overlay_source(n: Notice, sizes: list[tuple[float, float]]) -> str:
    """One overlay page per page of the paper: the banner on page 1, the footer on all."""
    out = [f'#set text(font: "{FONT}", size: 7.5pt, fill: luma(40))',
           "#set par(leading: 0.45em, justify: false)"]
    for i, (w, h) in enumerate(sizes):
        body = [f"#place(bottom + center, dy: -9pt, text(size: 6.5pt, fill: luma(90))"
                f"[{n.footer}])"]
        if i == 0:
            body.insert(0, (
                f"#place(top + left, dx: {MARGIN}pt, dy: 0pt, block(width: {w - 2 * MARGIN}pt, "
                f"height: {BANNER - 4}pt, align(horizon, [{n.banner}])))\n"
                f"#place(top + left, dx: {MARGIN}pt, dy: {BANNER - 4}pt, "
                f"line(length: {w - 2 * MARGIN}pt, stroke: 0.4pt + luma(150)))"))
        out.append(f"#page(width: {w}pt, height: {h}pt, margin: 0pt)[\n" + "\n".join(body)
                   + "\n]")
    return "\n".join(out) + "\n"


def stamp_notice(src: Path, dst: Path, n: Notice, typst: str, fonts: Path) -> None:
    """Shrink page 1 to make room for the banner, then lay the overlay on every page."""
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import ArrayObject, FloatObject, NameObject

    writer = PdfWriter(clone_from=src)
    for page in writer.pages:
        if page.rotation:
            page.transfer_rotation_to_content()
    boxes = [page.cropbox for page in writer.pages]
    sizes = [(float(b.width), float(b.height)) for b in boxes]
    with tempfile.TemporaryDirectory() as tmp:
        typ, pdf = Path(tmp) / "overlay.typ", Path(tmp) / "overlay.pdf"
        typ.write_text(overlay_source(n, sizes), encoding="utf-8")
        result = subprocess.run([typst, "compile", "--root", tmp, "--font-path", str(fonts),
                                 "--ignore-system-fonts", str(typ), str(pdf)],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"typst failed: {result.stderr.strip()[:300]}")
        overlay = PdfReader(pdf)

        first = writer.pages[0]
        box = boxes[0]
        left, bottom = float(box.left), float(box.bottom)
        w, h = sizes[0]
        s = (h - BANNER) / h
        ctm = (Transformation().translate(-left, -bottom).scale(s, s)
               .translate(left + w * (1 - s) / 2, bottom))
        first.add_transformation(ctm)
        for annot in first.get("/Annots") or []:  # keep the paper's own links in place
            a = annot.get_object()
            if "/Rect" in a:
                r = [float(x) for x in a["/Rect"]]
                x1, y1 = ctm.apply_on((r[0], r[1]))
                x2, y2 = ctm.apply_on((r[2], r[3]))
                a[NameObject("/Rect")] = ArrayObject(FloatObject(v) for v in (x1, y1, x2, y2))
            if "/QuadPoints" in a:
                q = [float(x) for x in a["/QuadPoints"]]
                a[NameObject("/QuadPoints")] = ArrayObject(
                    FloatObject(v) for i in range(0, len(q), 2)
                    for v in ctm.apply_on((q[i], q[i + 1])))

        for page, over, b in zip(writer.pages, overlay.pages, boxes, strict=True):
            page.merge_transformed_page(
                over, Transformation().translate(float(b.left), float(b.bottom)))
        with dst.open("wb") as f:
            writer.write(f)


# ---------------------------------------------------------------------------------------------
# download stamps on publisher copies
# ---------------------------------------------------------------------------------------------

# "Downloaded from … by Harvard University" / "… at Harvard University" / "… IP address …".
# Anonymous stamps ("… Wiley Online Library on [date]", "… by guest") are fine.
_STAMP = re.compile(r"Downloaded from \S+(?:,? Wiley Online Library)?\s+(?:by|at)\s+(?!guest\b)"
                    r"([^\n]{1,60})|from IP address", re.I)


# The licence line bioRxiv/medRxiv print on every page, or an arXiv identifier.
_PREPRINT = re.compile(r"license to display the preprint|\b(?:bio|med)Rxiv preprint\b|"
                       r"\barXiv:\d{4}\.\d{4,5}", re.I)


def first_pages_text(path: Path, n: int = 2) -> str:
    import logging
    import warnings

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return " ".join(p.extract_text() or "" for p in PdfReader(path).pages[:n])
        except Exception:
            return ""


def find_stamp(text: str) -> str | None:
    """A download stamp naming a person, an institution or an IP address."""
    m = _STAMP.search(text)
    return m.group(0).replace("\n", " ")[:120] if m else None


def is_preprint(text: str) -> bool:
    return bool(_PREPRINT.search(text))


HEADER_ZONE = 60.0  # points from the top edge where bioRxiv/medRxiv put their header links
_HEADER_LINK = re.compile(r"doi\.org/10\.1101/|creativecommons\.org/licenses", re.I)


def _block_text(block: list[tuple[list[Any], bytes]]) -> str:
    """The text a BT…ET block shows (literal strings only; enough for the servers' stamps)."""
    out = []
    for operands, op in block:
        if op not in (b"Tj", b"TJ", b"'", b'"'):
            continue
        for x in operands:
            for s in (x if isinstance(x, list) else [x]):
                raw = getattr(s, "original_bytes", None)
                if raw is None and isinstance(s, bytes):
                    raw = bytes(s)
                if raw is not None:
                    out.append(raw.decode("latin-1"))
    return "".join(out)


def strip_preprint_header(src: Path, dst: Path) -> tuple[int, int]:
    """Remove the preprint server's stamp (bioRxiv/medRxiv header, arXiv side note) from every
    page: the text blocks that say so and the header's links. Returns (pages changed, pages)."""
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, NameObject

    writer = PdfWriter(clone_from=src)
    changed = 0
    for page in writer.pages:
        content = page.get_contents()
        if content is None:
            continue
        kept: list[tuple[list[Any], bytes]] = []
        block: list[tuple[list[Any], bytes]] | None = None
        removed = False
        for operands, op in content.operations:
            if op == b"BT":
                block = [(operands, op)]
            elif block is not None:
                block.append((operands, op))
                if op == b"ET":
                    if _PREPRINT.search(_block_text(block)):
                        removed = True
                    else:
                        kept.extend(block)
                    block = None
            else:
                kept.append((operands, op))
        kept.extend(block or [])
        if not removed:
            continue
        content.operations = kept
        page.replace_contents(content)
        top = float(page.cropbox.top)
        annots = page.get("/Annots")
        if annots:
            keep = ArrayObject(
                a for a in annots
                if not (_HEADER_LINK.search(str(a.get_object().get("/A", {}).get("/URI", "")))
                        and float(a.get_object()["/Rect"][1]) >= top - HEADER_ZONE))
            page[NameObject("/Annots")] = keep
        changed += 1
    with dst.open("wb") as f:
        writer.write(f)
    return changed, len(writer.pages)


# ---------------------------------------------------------------------------------------------
# the build
# ---------------------------------------------------------------------------------------------

@dataclass
class Entry:
    id: str
    source: str | None  # publisher / author / pmc: the hosted file's origin
    file: str | None  # "pdfs/<ID>.pdf", relative to build/web/
    url: str | None  # what the icon opens when nothing is hosted
    available: str | None  # ISO date a green/bronze embargo ends
    notice: str | None  # the banner text on a green author copy
    policy: str | None  # lead / other
    compression: str | None  # "300 dpi, q90" or "original"
    size: int | None = None
    original_size: int | None = None
    key: str | None = None  # source + settings fingerprint, to skip unchanged files
    preprint: bool = False  # author.pdf is the server's preprint (stamp removed)

    @property
    def icon(self) -> bool:
        return bool(self.file or self.url)


@dataclass
class Result:
    entries: list[Entry]
    needs: dict[str, list[Need]] = field(default_factory=dict)
    stamps: dict[str, str] = field(default_factory=dict)
    preprints: dict[str, str] = field(default_factory=dict)  # author.pdf that is a preprint
    errors: dict[str, str] = field(default_factory=dict)
    today: dt.date = field(default_factory=dt.date.today)
    built: list[str] = field(default_factory=list)  # rebuilt this run (others reused)
    removed: list[str] = field(default_factory=list)
    ending: list[tuple[str, dt.date]] = field(default_factory=list)


def fingerprint(src: Path, policy: Policy, n: Notice | None, preprint: bool = False) -> str:
    h = hashlib.sha256()
    h.update(src.read_bytes())
    h.update(policy.key.encode())
    h.update((n.banner + n.footer if n else "").encode())
    h.update(str(VERSION).encode())
    if preprint:
        h.update(f"preprint-{PREPRINT_VERSION}".encode())
    return h.hexdigest()[:16]


def load_manifest(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("papers", {})


def build(db: Database, out: Path, today: dt.date | None = None, ids: list[str] | None = None,
          force: bool = False, compressor: Compressor | None = None,
          typst: str | None = None, fonts: Path | None = None) -> Result:
    """Build build/web/pdfs/ and the manifest. `ids` limits the (re)build to those papers;
    the others keep their manifest entries."""
    today = today or dt.date.today()
    pdf_dir = out / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "pdfs.json"
    old = load_manifest(manifest_path)
    result = Result([], today=today)
    if fonts is None:
        from acad.assets import fonts as bundled_fonts

        fonts = bundled_fonts(db.paths)

    for pub in sorted(db.publications.values(), key=lambda p: p.id):
        if ids and pub.id not in ids:
            if pub.id in old:
                result.entries.append(Entry(**old[pub.id]))
            continue
        folder = db.paths.files / pub.id
        have = present_variants(folder)
        web: WebPdf | None = web_pdf(pub, have, today)
        if web is None:
            continue
        if web.needs:
            result.needs[pub.id] = web.needs
        available = web.available.isoformat() if web.available else None
        if not web.source:
            result.entries.append(Entry(pub.id, None, None, web.url, available, None, None,
                                        None))
            continue
        src = folder / f"{web.source}.pdf"
        if web.source == "publisher" and (stamp := find_stamp(first_pages_text(src))):
            result.stamps[pub.id] = stamp
        green = web.source == "author" and bool(pub.oa and pub.oa.status == "green")
        preprint = web.source == "author" and is_preprint(first_pages_text(src, 1))
        n = notice(db, pub, preprint) if green else None
        policy = LEAD if is_lead(db, pub) else OTHER
        key = fingerprint(src, policy, n, preprint)
        dst = pdf_dir / f"{pub.id}.pdf"
        prev = old.get(pub.id)
        if not force and prev and prev.get("key") == key and dst.is_file():
            entry = Entry(**prev)
            entry.url, entry.available = None, available
            result.entries.append(entry)
            if preprint:
                result.preprints[pub.id] = "server header removed (unchanged since the last build)"
            continue
        try:
            with tempfile.TemporaryDirectory() as tmp:
                stamped = src
                if preprint:
                    stamped = Path(tmp) / "unstamped.pdf"
                    pages, total = strip_preprint_header(src, stamped)
                    result.preprints[pub.id] = (
                        f"server header removed on {pages} of {total} pages" if pages
                        else "server header not found in the page text; left as is")
                if n:
                    if typst is None:
                        raise RuntimeError("typst not found (needed for the notice)")
                    noticed = Path(tmp) / "noticed.pdf"
                    stamp_notice(stamped, noticed, n, typst, fonts)
                    stamped = noticed
                if compressor is None:
                    raise RuntimeError("ghostscript not found")
                used = compress(stamped, dst, policy, compressor)
        except Exception as e:  # report and carry on with the other papers
            result.errors[pub.id] = str(e)
            dst.unlink(missing_ok=True)
            continue
        result.built.append(pub.id)
        result.entries.append(Entry(
            pub.id, web.source, f"pdfs/{pub.id}.pdf", None, available,
            n.plain if n else None, policy.name, used, dst.stat().st_size,
            src.stat().st_size, key, preprint))

    hosted = {e.id for e in result.entries if e.file}
    for f in pdf_dir.glob("*.pdf"):
        if f.stem not in hosted:
            f.unlink()
            result.removed.append(f.stem)
    pubs = [db.publications[e.id] for e in result.entries]
    result.ending = [(p.id, d) for p, d in embargo_ending(pubs, today)]
    manifest_path.write_text(json.dumps(
        {"generated": today.isoformat(),
         "papers": {e.id: asdict(e) for e in result.entries}}, indent=1, ensure_ascii=False)
        + "\n", encoding="utf-8")
    return result


def report(result: Result, path: Path) -> Path:
    hosted = [e for e in result.entries if e.file]
    linked = [e for e in result.entries if not e.file and e.url]
    none = [e for e in result.entries if not e.icon]
    total = sum(e.size or 0 for e in hosted)
    before = sum(e.original_size or 0 for e in hosted)
    lines = ["# Web PDFs\n",
             f"{len(hosted)} hosted ({before / MB:.1f} MB before, {total / MB:.1f} MB after "
             f"compression), {len(linked)} linking to the PMC copy, {len(none)} without a PDF "
             f"icon. Files in `build/web/pdfs/`, manifest `build/web/pdfs.json`.\n"]
    if result.errors:
        lines += ["\n## Failed (not hosted this time)\n"]
        lines += [f"- `{k}`: {v}" for k, v in sorted(result.errors.items())]
    if result.stamps:
        lines += ["\n## Publisher copies with an identifying download stamp\n",
                  "Replace these `publisher.pdf` files with a copy downloaded while logged out "
                  "(or the PMC copy):\n"]
        lines += [f"- `{k}`: {v}" for k, v in sorted(result.stamps.items())]
    if result.preprints:
        lines += ["\n## author.pdf is the preprint, not the accepted manuscript\n",
                  "The server's header was removed and the notice says \"Author's version "
                  "(preprint)\". If you find the accepted manuscript, replace `author.pdf`: the "
                  "next build sees the new file and rebuilds that paper only.\n"]
        lines += [f"- `{k}`: {v}" for k, v in sorted(result.preprints.items())]
    needs = [(k, x) for k, v in sorted(result.needs.items()) for x in v]
    if needs:
        lines += ["\n## Files the PDF icon still needs\n",
                  "| ID | | File | Why | Where |", "|---|---|---|---|---|"]
        lines += [f"| {k} | {x.level} | {x.file} | {x.why} | {x.url or ''} |" for k, x in needs]
    if result.ending:
        lines += ["\n## Embargoes ending in the next 90 days (rebuild after the date)\n"]
        lines += [f"- `{k}`: {d.isoformat()}" for k, d in result.ending]
    lines += ["\n## Hosted\n", "| ID | File | Rule | Compression | Size | Notice |",
              "|---|---|---|---|---|---|"]
    for e in hosted:
        size = f"{(e.original_size or 0) / MB:.1f} → {(e.size or 0) / MB:.1f} MB"
        lines.append(f"| {e.id} | {e.source}.pdf | {e.policy} | {e.compression} | {size} | "
                     f"{'yes' if e.notice else ''} |")
    if linked:
        lines += ["\n## Icon opens the PMC copy online\n"]
        lines += [f"- `{e.id}`: {e.url}" + (f" (own copy from {e.available})"
                                             if e.available else "") for e in linked]
    if none:
        lines += ["\n## No PDF icon\n"]
        for e in none:
            if e.available and e.available > result.today.isoformat():
                why = f"embargo until {e.available}"
            else:
                why = ", ".join(x.file for x in result.needs.get(e.id, [])) or ""
                why = f"waiting for {why}" if why else ""
            lines.append(f"- `{e.id}`" + (f" ({why})" if why else ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
