"""Full text as markdown for LLMs: one files/<ID>/fulltext.md per paper.

Which papers: published journal articles and conference papers (any genre), accepted or in-press
ones once they have a PDF, and posted preprints whose follow-up paper is not out yet. Not
abstracts, theses, talks or manuscripts. Source: publisher.pdf (a preprint: author.pdf; an
accepted paper without publisher.pdf: author.pdf).

How: docling converts the PDF (no OCR, tables kept, figures reduced to their captions). Papers
whose fast pass leaves equation placeholders are converted again with docling's formula model,
which writes the equations as LaTeX (about 30 s per equation, once). A preprint server's stamp is
removed from the PDF first. Each file starts with a YAML header naming the record and the source
file's fingerprint; a paper is converted again only when its source file changes (or with
--force), so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from acad import yamlio
from acad.db import Database
from acad.files import present_variants
from acad.models.publication import FOLLOW_UP_STATUSES, Publication
from acad.outputs.webpdfs import first_pages_text, is_preprint, strip_preprint_header

VERSION = 1  # bump to convert every paper again after a change to the conversion
CLEANUP = 2  # bump after a change to `clean`: existing files are re-cleaned, not reconverted
FILENAME = "fulltext.md"
PAPER_TYPES = ("journal_article", "conference_paper")
FORMULA = "<!-- formula-not-decoded -->"


class Converter(Protocol):
    name: str  # "docling 2.151.1"

    def __call__(self, pdf: Path, formulas: bool) -> str: ...


# ---------------------------------------------------------------------------------------------
# which papers, from which file
# ---------------------------------------------------------------------------------------------

@dataclass
class Pick:
    source: str | None  # "publisher" / "author" / "pmc"; None while the file is missing
    wanted: str  # the file asked for when missing ("publisher.pdf")
    note: str = ""


def superseded(db: Database, pub: Publication) -> str | None:
    """A preprint's follow-up paper that replaces it in the corpus: published, or accepted / in
    press with a PDF in its folder. `external` follow-ups (not in this record) do not."""
    for fid in pub.followed_by:
        follow = db.publications.get(fid)
        if follow is None or follow.status not in FOLLOW_UP_STATUSES:
            continue
        if follow.status == "published" or \
                present_variants(db.paths.files / fid) & {"publisher", "author"}:
            return fid
    return None


def pick(db: Database, pub: Publication, have: set[str]) -> Pick | None:
    """The source file for a paper in the corpus; None for records that are not."""
    if pub.type in PAPER_TYPES and pub.status == "published":
        order, wanted = ("publisher", "pmc", "author"), "publisher.pdf"
    elif pub.type in PAPER_TYPES and pub.status in ("accepted", "in_press"):
        order, wanted = ("publisher", "author"), "publisher.pdf or author.pdf"
    elif pub.type == "preprint" and pub.status == "posted" and not superseded(db, pub):
        order, wanted = ("author",), "author.pdf"
    else:
        return None
    source = next((s for s in order if s in have), None)
    note = ""
    if source and source != order[0] and pub.status == "published":
        note = f"publisher.pdf missing; converted {source}.pdf"
    return Pick(source, wanted, note)


# ---------------------------------------------------------------------------------------------
# the file: YAML header + markdown
# ---------------------------------------------------------------------------------------------

def venue(pub: Publication) -> str | None:
    for v in (pub.journal, pub.proceedings, pub.server):
        if v:
            return v.name
    return pub.event.name if pub.event else None


def fingerprint(src: Path) -> str:
    return hashlib.sha256(src.read_bytes()).hexdigest()


def key(sha: str) -> str:
    return f"{sha[:16]}-v{VERSION}"


def header(pub: Publication, source: str, sha: str, converter: str, equations: int,
           formulas: bool, today: dt.date) -> dict:
    d = pub.date.published or pub.date.online or pub.date.accepted
    out = {
        "id": pub.id,
        "title": pub.title,
        "authors": [a.name for a in pub.authors],
        "type": pub.type,
        "genre": pub.genre,
        "status": pub.status,
        "peer_reviewed": pub.is_peer_reviewed,
        "venue": venue(pub),
        "date": d.iso() if d else None,
        "doi": pub.ids.doi,
        "pmid": pub.ids.pmid,
        "source": f"{source}.pdf",
        "source_sha256": sha,
        "key": key(sha),
        "converter": converter,
        "equations": equations,
        "equations_as_latex": formulas,
        "cleanup": CLEANUP,
        "converted": today.isoformat(),
    }
    return {k: v for k, v in out.items() if v is not None}


def read_header(path: Path) -> dict | None:
    """The YAML header of an existing fulltext.md (None if absent or not ours)."""
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    try:
        data = yamlio._yaml().load(m.group(1))
    except Exception:
        return None
    return dict(data) if isinstance(data, dict) and "key" in data else None


# Lines that are page furniture, not content: preprint licence lines and download stamps.
_NOISE = re.compile(
    r"license to display the preprint|^\W*(?:bio|med)Rxiv preprint\W*$|"
    r"^\s*Downloaded from \S+|See the Terms and Conditions \(https?://onlinelibrary", re.I)


_ENTITIES = {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'"}


def clean(md: str) -> str:
    """Idempotent: running it on its own output changes nothing."""
    md = md.replace("\u00ad", "")  # soft hyphens (Wiley PDFs): invisible, but split words
    for entity, char in _ENTITIES.items():  # docling escapes these; plain text reads better
        md = md.replace(entity, char)
    lines = [ln for ln in md.splitlines() if not _NOISE.search(ln)]
    out: list[str] = []
    for ln in lines:  # collapse runs of image placeholders and blank lines
        if ln.strip() == "<!-- image -->" and "<!-- image -->" in out[-2:]:
            continue
        if not ln.strip() and out and not out[-1].strip():
            continue
        out.append(ln)
    return "\n".join(out).strip() + "\n"


def write(path: Path, head: dict, md: str) -> None:
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(f"---\n{yamlio.dumps(head)}---\n\n{md}", encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------------------------------------
# docling
# ---------------------------------------------------------------------------------------------

class Docling:
    """docling, loaded on first use (imports take seconds; models download once into
    ~/.cache/huggingface)."""

    def __init__(self) -> None:
        from importlib.metadata import version

        self.name = f"docling {version('docling')}"
        self._conv: dict[bool, object] = {}

    def _converter(self, formulas: bool):
        if formulas not in self._conv:
            import logging

            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption

            logging.getLogger("docling").setLevel(logging.ERROR)
            try:  # model-loading progress bars and notices
                from transformers.utils import logging as tlog

                tlog.set_verbosity_error()
                tlog.disable_progress_bar()
            except ImportError:
                pass
            opts = PdfPipelineOptions(do_ocr=False, do_table_structure=True,
                                      do_formula_enrichment=formulas)
            self._conv[formulas] = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
        return self._conv[formulas]

    def __call__(self, pdf: Path, formulas: bool) -> str:
        return self._converter(formulas).convert(pdf).document.export_to_markdown()


def docling_available() -> bool:
    from importlib.util import find_spec

    return find_spec("docling") is not None


# ---------------------------------------------------------------------------------------------
# the build
# ---------------------------------------------------------------------------------------------

@dataclass
class Item:
    id: str
    source: str | None  # "publisher.pdf"; None while missing
    state: str  # converted / unchanged / waiting / failed
    note: str = ""
    equations: int = 0
    formulas: bool = False
    seconds: float = 0.0
    chars: int = 0


@dataclass
class Result:
    items: list[Item] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)  # fulltext.md of papers no longer in

    def of(self, state: str) -> list[Item]:
        return [i for i in self.items if i.state == state]


def plan(db: Database, ids: list[str] | None = None) -> list[tuple[Publication, Pick]]:
    out = []
    for pub in sorted(db.publications.values(), key=lambda p: p.id):
        if ids and pub.id not in ids:
            continue
        p = pick(db, pub, present_variants(db.paths.files / pub.id))
        if p:
            out.append((pub, p))
    return out


def build(db: Database, converter: Callable[[], Converter], ids: list[str] | None = None,
          force: bool = False, formulas: bool = True, today: dt.date | None = None,
          progress: Callable[[str], None] = lambda _: None) -> Result:
    """Convert the papers whose fulltext.md is missing or out of date. `converter` makes the
    converter, called only when something needs converting (loading docling takes seconds)."""
    import time

    today = today or dt.date.today()
    result = Result()
    todo = plan(db, ids)
    conv: Converter | None = None
    for n, (pub, p) in enumerate(todo, 1):
        tag = f"[{n}/{len(todo)}] {pub.id}"
        if p.source is None:
            result.items.append(Item(pub.id, None, "waiting", f"needs {p.wanted}"))
            continue
        folder = db.paths.files / pub.id
        src, out = folder / f"{p.source}.pdf", folder / FILENAME
        sha = fingerprint(src)
        old = read_header(out)
        upgrade = formulas and old and old.get("equations") and \
            not old.get("equations_as_latex")
        if not force and old and old.get("key") == key(sha) and not upgrade:
            if old.get("cleanup", 1) < CLEANUP:  # newer cleanup: re-clean, don't reconvert
                text = out.read_text(encoding="utf-8")
                body = text.split("\n---\n", 1)[1].lstrip("\n")
                write(out, {**old, "cleanup": CLEANUP}, clean(body))
                progress(f"{tag}: re-cleaned")
            result.items.append(Item(pub.id, src.name, "unchanged", p.note,
                                     old.get("equations", 0), old.get("equations_as_latex",
                                                                      False)))
            continue
        if conv is None:
            conv = converter()
        started = time.time()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pdf = src
                note = p.note
                if p.source == "author" and is_preprint(first_pages_text(src, 1)):
                    pdf = Path(tmp) / "unstamped.pdf"
                    pages, total = strip_preprint_header(src, pdf)
                    note = "; ".join(x for x in (note, f"preprint stamp removed on {pages} of "
                                                       f"{total} pages") if x)
                progress(f"{tag}: converting {src.name}")
                md = conv(pdf, False)
                equations = md.count(FORMULA)
                decoded = False
                if equations and formulas:
                    progress(f"{tag}: {equations} equations, converting again with the "
                             f"formula model (about {equations * 30 // 60 + 1} min)")
                    md = conv(pdf, True)
                    decoded = True
            md = clean(md)
            write(out, header(pub, p.source, sha, conv.name, equations, decoded, today), md)
        except Exception as e:  # report and carry on with the other papers
            result.items.append(Item(pub.id, src.name, "failed", f"{type(e).__name__}: {e}"))
            progress(f"{tag}: FAILED {e}")
            continue
        secs = time.time() - started
        result.items.append(Item(pub.id, src.name, "converted", note, equations, decoded,
                                 round(secs, 1), len(md)))
        progress(f"{tag}: done in {secs:.0f} s")

    if not ids:  # remove files of papers that left the corpus (e.g. a preprint now published)
        keep = {pub.id for pub, _ in todo}
        for f in db.paths.files.glob(f"*/{FILENAME}"):
            if f.parent.name not in keep and read_header(f):
                f.unlink()
                result.removed.append(f.parent.name)
    return result


def report(result: Result, path: Path) -> Path:
    done, same = result.of("converted"), result.of("unchanged")
    waiting, failed = result.of("waiting"), result.of("failed")
    have = done + same
    lines = ["# Full text (markdown)\n",
             f"{len(have)} papers have `files/<ID>/{FILENAME}` ({len(done)} converted this run, "
             f"{len(same)} unchanged), {len(waiting)} waiting for a PDF, {len(failed)} failed.\n"]
    if failed:
        lines += ["\n## Failed\n"] + [f"- `{i.id}`: {i.note}" for i in failed]
    if waiting:
        lines += ["\n## Waiting for a PDF\n"] + [f"- `{i.id}`: {i.note}" for i in waiting]
    if result.removed:
        lines += ["\n## Removed (no longer in the corpus)\n"]
        lines += [f"- `{r}`" for r in sorted(result.removed)]
    notes = [i for i in have if i.note]
    if notes:
        lines += ["\n## Notes\n"] + [f"- `{i.id}`: {i.note}" for i in notes]
    lines += ["\n## Papers\n", "| ID | Source | Equations | This run |", "|---|---|---|---|"]
    for i in sorted(have, key=lambda i: i.id):
        eq = f"{i.equations} (LaTeX)" if i.formulas else (str(i.equations) if i.equations
                                                         else "")
        run = f"converted, {i.seconds:.0f} s" if i.state == "converted" else "unchanged"
        lines.append(f"| {i.id} | {i.source} | {eq} | {run} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
