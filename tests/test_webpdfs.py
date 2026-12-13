"""Web PDFs: compression rules, the notice, download stamps, the build."""

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link

from acad.db import Database
from acad.outputs.webpdfs import (
    LEAD,
    OTHER,
    Policy,
    Preset,
    build,
    compress,
    find_stamp,
    ghostscript,
    is_lead,
    is_preprint,
    notice,
    qfactor,
    report,
    strip_preprint_header,
)
from acad.paths import Paths

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
TODAY = dt.date(2026, 11, 21)
needs_tools = pytest.mark.skipif(not (shutil.which("gs") and shutil.which("typst")),
                                 reason="ghostscript and typst needed")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "repo"
    shutil.copytree(SAMPLE, dest)
    return dest


def make_pdf(path: Path, pages: int = 2, padding: int = 0, link: bool = True) -> Path:
    """A small PDF; `padding` bytes of uncompressed metadata set its size."""
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(612, 792)
    if link:
        w.add_annotation(0, Link(rect=(100, 700, 200, 720), url="https://example.org"))
    if padding:
        w.add_metadata({"/Padding": "x" * padding})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        w.write(f)
    return path


def edit(repo: Path, rid: str, old: str, new: str) -> None:
    path = repo / "data/publications" / f"{rid}.yaml"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


# -- rules ------------------------------------------------------------------------------------

def test_lead_is_first_or_last_or_equal():
    db = Database.load(Paths(SAMPLE))
    li = db.publications["Doe_SalienceNetwork"]
    assert is_lead(db, li)  # first author
    assert is_lead(db, db.publications["Moreau_AttentionHubs"])  # co-senior, not last
    mid = li.model_copy(update={"authors": [li.authors[1], li.authors[0], li.authors[2]]})
    assert not is_lead(db, mid)
    co_first = mid.model_copy(update={"authors": [
        li.authors[1], li.authors[0].model_copy(update={"equal": "first"}), li.authors[2]]})
    assert is_lead(db, co_first)
    last = mid.model_copy(update={"authors": [li.authors[1], li.authors[2], li.authors[0]]})
    assert is_lead(db, last)


def test_qfactor():
    assert (qfactor(90), qfactor(85), qfactor(80), qfactor(50)) == (0.2, 0.3, 0.4, 1.0)


def test_policies_match_the_agreed_rules():
    assert [(p.dpi, p.quality) for p in LEAD.presets] == [(300, 90)]
    assert (LEAD.cap, LEAD.min_saving) == (None, 0.10)
    assert [(p.dpi, p.quality) for p in OTHER.presets] == [(200, 85), (150, 80)]
    assert (OTHER.cap, OTHER.min_saving) == (5_000_000, 0.05)


def fake(sizes: dict[int, int]):
    """A compressor whose output size depends on the dpi."""
    calls = []

    def run(preset: Preset, src: Path, dst: Path) -> None:
        calls.append(preset.dpi)
        make_pdf(dst, padding=sizes[preset.dpi])
    return run, calls


@pytest.mark.parametrize("orig, sizes, policy, used, tried", [
    (10_000_000, {200: 3_000_000, 150: 1}, OTHER, "200 dpi, q85", [200]),  # under the cap
    (10_000_000, {200: 6_000_000, 150: 4_000_000}, OTHER, "150 dpi, q80", [200, 150]),
    (10_000_000, {200: 7_000_000, 150: 6_000_000}, OTHER, "150 dpi, q80", [200, 150]),  # floor
    (5_000_000, {200: 4_900_000}, OTHER, "original", [200]),  # saves 2% < 5%
    (5_000_000, {200: 4_600_000}, OTHER, "200 dpi, q85", [200]),  # saves 8% >= 5%
    (12_000_000, {300: 11_000_000}, LEAD, "original", [300]),  # saves 8% < 10%
    (12_000_000, {300: 9_000_000}, LEAD, "300 dpi, q90", [300]),  # any size is kept
])
def test_compress_choices(tmp_path, orig, sizes, policy, used, tried):
    src = make_pdf(tmp_path / "src.pdf", padding=orig)
    run, calls = fake(sizes)
    dst = tmp_path / "dst.pdf"
    assert compress(src, dst, policy, run) == used
    assert calls == tried
    if used == "original":
        assert dst.read_bytes() == src.read_bytes()


def test_compress_rejects_a_changed_page_count(tmp_path):
    src = make_pdf(tmp_path / "src.pdf", pages=3, padding=100_000)

    def broken(preset, s, d):
        make_pdf(d, pages=1)
    with pytest.raises(RuntimeError, match="page count"):
        compress(src, tmp_path / "dst.pdf", Policy("x", (Preset(200, 85),), None, 0.05), broken)


# -- notice and stamps ------------------------------------------------------------------------

def test_notice_default_wording():
    db = Database.load(Paths(SAMPLE))
    n = notice(db, db.publications["Moreau_AttentionHubs"])
    assert n.plain == ("Accepted manuscript. Published in Human Brain Mapping 46:e70352 (2025). "
                       "Final version: https://doi.org/10.5555/hbm.70352.")
    assert '#link("https://doi.org/10.5555/hbm.70352")' in n.banner
    assert "doi.org/10.5555/hbm.70352" in n.footer


def test_notice_uses_the_venue_wording(repo):
    (repo / "data/venues.yaml").write_text(
        "- name: Human Brain Mapping\n  kind: journal\n  model: hybrid\n"
        "  notice: 'This is the accepted version of an article in {journal} ({year}): {doi}'\n")
    db = Database.load(Paths(repo))
    n = notice(db, db.publications["Moreau_AttentionHubs"])
    assert n.plain == ("This is the accepted version of an article in Human Brain Mapping "
                       "(2025): https://doi.org/10.5555/hbm.70352")
    assert n.banner.count("#link(") == 1


@pytest.mark.parametrize("text, found", [
    ("Downloaded from https://onlinelibrary.wiley.com/doi/10.5555/hbm.70352 by Brian Okafor , "
     "Wiley Online Library on [21/11/2026]", True),
    ("Downloaded from https://www.pnas.org by Dana Farber Cancer Inst on October 6, 2026 from "
     "IP address 1.2.3.4.", True),
    ("Downloaded from https://www.science.org at Harvard University on May 02, 2024", True),
    ("Downloaded from https://onlinelibrary.wiley.com/doi/10.5555/hbm.70352, Wiley Online "
     "Library on [21/11/2026]. See the Terms and Conditions", False),
    ("Downloaded from academic.oup.com/brain/article/141/1/117/4746664 by guest on 21 "
     "November 2026", False),
    ("An ordinary page of text.", False),
])
def test_identifying_stamps(text, found):
    assert bool(find_stamp(text)) == found


# -- the build --------------------------------------------------------------------------------

def tools():
    return ghostscript(shutil.which("gs")), shutil.which("typst")


def setup_green(repo: Path) -> None:
    edit(repo, "Moreau_AttentionHubs", "ids: {doi: 10.5555/hbm.70352",
         "publisher: Wiley\nids: {doi: 10.5555/hbm.70352")
    path = repo / "data/publications/Moreau_AttentionHubs.yaml"
    path.write_text(path.read_text() + "oa: {status: green, embargo: 0}\n")
    make_pdf(repo / "files/Moreau_AttentionHubs/author.pdf", pages=2)
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf", pages=1)


@needs_tools
def test_build_hosts_links_and_stamps_the_notice(repo):
    setup_green(repo)
    gs, typst = tools()
    out = repo / "build/web"
    result = build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    assert not result.errors
    assert sorted(result.built) == ["Doe_SalienceNetwork", "Moreau_AttentionHubs"]
    papers = json.loads((out / "pdfs.json").read_text())["papers"]
    cam = papers["Moreau_AttentionHubs"]
    assert (cam["source"], cam["policy"]) == ("author", "lead")
    assert cam["file"] == "pdfs/Moreau_AttentionHubs.pdf"
    assert cam["notice"].startswith("Accepted manuscript. Published in Human Brain Mapping")
    assert papers["Doe_SalienceNetwork"]["notice"] is None  # gold: the publisher's copy as is

    pdf = PdfReader(out / "pdfs/Moreau_AttentionHubs.pdf")
    assert len(pdf.pages) == 2
    assert "Accepted manuscript" in pdf.pages[0].extract_text()
    uris = [a.get_object().get("/A", {}).get("/URI") for a in pdf.pages[0]["/Annots"]]
    assert "https://doi.org/10.5555/hbm.70352" in uris  # the banner/footer link
    own = next(a.get_object() for a in pdf.pages[0]["/Annots"]
               if a.get_object().get("/A", {}).get("/URI") == "https://example.org")
    assert float(own["/Rect"][3]) < 720  # the page's own link moved down with the content
    assert "https://doi.org/10.5555/hbm.70352" in [
        a.get_object().get("/A", {}).get("/URI") for a in pdf.pages[1]["/Annots"]]  # footer

    report(result, repo / "build/reports/web-pdfs.md")
    assert "| Moreau_AttentionHubs | author.pdf | lead |" in (
        repo / "build/reports/web-pdfs.md").read_text()


@needs_tools
def test_build_reuses_unchanged_files_and_removes_stale_ones(repo):
    setup_green(repo)
    gs, typst = tools()
    out = repo / "build/web"
    build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    again = build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    assert again.built == []  # nothing changed
    # under embargo: nothing hosted, the stale file goes
    edit(repo, "Moreau_AttentionHubs", "{status: green, embargo: 0}",
         "{status: green, embargo: 24}")
    later = build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    assert later.removed == ["Moreau_AttentionHubs"]
    assert not (out / "pdfs/Moreau_AttentionHubs.pdf").exists()
    entry = next(e for e in later.entries if e.id == "Moreau_AttentionHubs")
    assert (entry.file, entry.url, entry.available) == (None, None, "2027-10-31")


def test_build_reports_failures_and_keeps_going(repo):
    setup_green(repo)

    def boom(preset, src, dst):
        raise RuntimeError("ghostscript failed: boom")
    result = build(Database.load(Paths(repo)), repo / "build/web", TODAY, compressor=boom,
                   typst=None)
    assert set(result.errors) == {"Moreau_AttentionHubs", "Doe_SalienceNetwork"}
    assert "typst not found" in result.errors["Moreau_AttentionHubs"]
    assert not list((repo / "build/web/pdfs").glob("*.pdf"))


@pytest.mark.parametrize("text, found", [
    ("bioRxiv preprint doi: https://doi.org/10.5555/2021.03.31.437922; ... who has granted "
     "bioRxiv a license to display the preprint in perpetuity.", True),
    ("arXiv:2301.01234v2 [eess.IV] 5 Jan 2023", True),
    ("Accepted manuscript of an article in NeuroImage; see the published version.", False),
])
def test_preprint_detection(text, found):
    assert is_preprint(text) == found


def make_preprint(path: Path) -> Path:
    """One page with body text, a bioRxiv-style header and the header's link."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    page = w.add_blank_page(612, 792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
    s = DecodedStreamObject()
    s.set_data(b"BT /F1 12 Tf 72 700 Td (Body text stays) Tj ET\n"
               b"BT /F1 8 Tf 72 770 Td [(doi: https://doi.org/10.1101/x; who has granted )"
               b"(bioRxiv a license to display the preprint in perpetuity.)] TJ ET\n")
    page[NameObject("/Contents")] = w._add_object(s)
    w.add_annotation(0, Link(rect=(100, 768, 300, 780), url="https://doi.org/10.1101/x"))
    w.add_annotation(0, Link(rect=(100, 400, 300, 410), url="https://doi.org/10.1101/y"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        w.write(f)
    return path


def test_strip_preprint_header(tmp_path):
    src = make_preprint(tmp_path / "pre.pdf")
    assert is_preprint(PdfReader(src).pages[0].extract_text())
    assert strip_preprint_header(src, tmp_path / "out.pdf") == (1, 1)
    page = PdfReader(tmp_path / "out.pdf").pages[0]
    text = page.extract_text()
    assert "Body text stays" in text and "bioRxiv" not in text
    uris = [a.get_object()["/A"]["/URI"] for a in page["/Annots"]]
    assert uris == ["https://doi.org/10.1101/y"]  # a link in the body is not the header's
    assert strip_preprint_header(make_pdf(tmp_path / "plain.pdf"), tmp_path / "o2.pdf")[0] == 0


def test_notice_for_a_preprint():
    db = Database.load(Paths(SAMPLE))
    n = notice(db, db.publications["Moreau_AttentionHubs"], preprint=True)
    assert n.plain.startswith("Author's version (preprint). Published in Human Brain Mapping")
    assert n.footer.startswith("Author's version (preprint) · ")


@needs_tools
def test_build_strips_a_preprint_and_rebuilds_when_replaced(repo):
    setup_green(repo)
    make_preprint(repo / "files/Moreau_AttentionHubs/author.pdf")
    gs, typst = tools()
    out = repo / "build/web"
    first = build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    assert first.preprints == {"Moreau_AttentionHubs": "server header removed on 1 of 1 pages"}
    text = PdfReader(out / "pdfs/Moreau_AttentionHubs.pdf").pages[0].extract_text()
    assert "version (preprint)" in text and "bioRxiv" not in text
    again = build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    assert again.built == [] and "Moreau_AttentionHubs" in again.preprints  # still reported
    # the accepted manuscript turns up: only that paper is rebuilt, as an accepted manuscript
    make_pdf(repo / "files/Moreau_AttentionHubs/author.pdf", pages=2)
    later = build(Database.load(Paths(repo)), out, TODAY, compressor=gs, typst=typst)
    assert later.built == ["Moreau_AttentionHubs"] and later.preprints == {}
    entry = next(e for e in later.entries if e.id == "Moreau_AttentionHubs")
    assert entry.notice.startswith("Accepted manuscript") and not entry.preprint
