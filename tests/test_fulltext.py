"""Full text as markdown: which papers, from which file, the header, reuse."""

import datetime as dt
import shutil
from pathlib import Path

import pytest
from test_webpdfs import edit, make_pdf, make_preprint

from acad.db import Database
from acad.outputs.fulltext import FILENAME, FORMULA, build, clean, plan, read_header, report
from acad.paths import Paths

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
TODAY = dt.date(2026, 11, 21)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "repo"
    shutil.copytree(SAMPLE, dest)
    return dest


class Fake:
    """Records the calls; the fast pass leaves `equations` placeholders."""

    name = "fake 1.0"

    def __init__(self, equations: int = 0, fail: str | None = None):
        self.equations, self.fail, self.calls = equations, fail, []

    def __call__(self, pdf: Path, formulas: bool) -> str:
        self.calls.append((pdf.parent.name if pdf.name != "unstamped.pdf" else "unstamped",
                           formulas))
        if self.fail and self.fail in str(pdf):
            raise RuntimeError("broken PDF")
        body = "\n".join("$$x^2$$" if formulas else FORMULA for _ in range(self.equations))
        return f"## Title\n\nBody text.\n\n{body}\n"


def ids(db):
    return {pub.id: p.source for pub, p in plan(db)}


def test_corpus_selection(repo):
    db = Database.load(Paths(repo))
    # published articles yes; abstract, thesis and the preprint whose paper is out: no
    assert ids(db) == {"Moreau_AttentionHubs": None, "Doe_SalienceNetwork": None}
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf")
    make_pdf(repo / "files/Moreau_AttentionHubs/pmc.pdf")
    assert ids(Database.load(Paths(repo))) == {"Moreau_AttentionHubs": "pmc",
                                               "Doe_SalienceNetwork": "publisher"}


def test_preprint_counts_until_its_paper_is_out(repo):
    edit(repo, "Doe_SalienceNetwork", "status: published", "status: accepted")
    db = Database.load(Paths(repo))
    assert "Doe_SalienceNetwork_bioRxiv" in ids(db)  # the accepted paper has no PDF yet
    make_pdf(repo / "files/Doe_SalienceNetwork/author.pdf")
    got = ids(Database.load(Paths(repo)))
    assert "Doe_SalienceNetwork_bioRxiv" not in got and got["Doe_SalienceNetwork"] == "author"


def test_build_converts_writes_the_header_and_reuses(repo):
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf")
    db = Database.load(Paths(repo))
    fake = Fake()
    res = build(db, lambda: fake, today=TODAY)
    assert [i.id for i in res.of("converted")] == ["Doe_SalienceNetwork"]
    assert [i.id for i in res.of("waiting")] == ["Moreau_AttentionHubs"]
    out = repo / "files/Doe_SalienceNetwork" / FILENAME
    head = read_header(out)
    assert head["id"] == "Doe_SalienceNetwork" and head["source"] == "publisher.pdf"
    assert head["converter"] == "fake 1.0" and head["converted"] == "2026-11-21"
    assert head["authors"][0] == "Doe, Jian" and head["equations"] == 0
    assert "Body text." in out.read_text()
    # nothing changed: no conversion (the converter is not even created)
    again = build(db, lambda: pytest.fail("converter created"), today=TODAY)
    assert [i.id for i in again.of("unchanged")] == ["Doe_SalienceNetwork"]
    # a new source file: converted again
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf", pages=3)
    assert [i.id for i in build(db, lambda: fake).of("converted")] == ["Doe_SalienceNetwork"]
    report(again, repo / "build/reports/fulltext.md")
    assert "Waiting for a PDF" in (repo / "build/reports/fulltext.md").read_text()


def test_formula_pass_only_when_there_are_equations(repo):
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf")
    db = Database.load(Paths(repo))
    fake = Fake(equations=3)
    build(db, lambda: fake, formulas=False)
    assert fake.calls == [("Doe_SalienceNetwork", False)]
    out = repo / "files/Doe_SalienceNetwork" / FILENAME
    assert read_header(out)["equations_as_latex"] is False
    # later with formulas on: converted again although the PDF is the same
    build(db, lambda: fake)
    assert fake.calls[1:] == [("Doe_SalienceNetwork", False), ("Doe_SalienceNetwork", True)]
    head = read_header(out)
    assert head["equations"] == 3 and head["equations_as_latex"] is True
    assert "$$x^2$$" in out.read_text() and FORMULA not in out.read_text()


def test_preprint_stamp_removed_before_converting(repo):
    edit(repo, "Doe_SalienceNetwork", "status: published", "status: submitted")
    make_preprint(repo / "files/Doe_SalienceNetwork_bioRxiv/author.pdf")
    fake = Fake()
    res = build(Database.load(Paths(repo)), lambda: fake, ids=["Doe_SalienceNetwork_bioRxiv"])
    assert fake.calls == [("unstamped", False)]
    assert "preprint stamp removed on 1 of 1 pages" in res.of("converted")[0].note


def test_failures_are_reported_and_others_continue(repo):
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf")
    make_pdf(repo / "files/Moreau_AttentionHubs/publisher.pdf")
    res = build(Database.load(Paths(repo)), lambda: Fake(fail="Moreau"))
    assert [i.id for i in res.of("failed")] == ["Moreau_AttentionHubs"]
    assert [i.id for i in res.of("converted")] == ["Doe_SalienceNetwork"]
    assert not (repo / "files/Moreau_AttentionHubs" / FILENAME).exists()


def test_leaving_the_corpus_removes_the_file(repo):
    edit(repo, "Doe_SalienceNetwork", "status: published", "status: submitted")
    make_pdf(repo / "files/Doe_SalienceNetwork_bioRxiv/author.pdf")
    build(Database.load(Paths(repo)), lambda: Fake())
    out = repo / "files/Doe_SalienceNetwork_bioRxiv" / FILENAME
    assert out.is_file()
    edit(repo, "Doe_SalienceNetwork", "status: submitted", "status: published")
    res = build(Database.load(Paths(repo)), lambda: Fake())
    assert res.removed == ["Doe_SalienceNetwork_bioRxiv"] and not out.exists()


def test_clean_drops_page_furniture():
    md = ("## Title\n\n. CC-BY 4.0 who has granted medRxiv a license to display the preprint\n\n"
          "Downloaded from https://academic.oup.com/x by guest on 1 May 2024\n\n"
          "<!-- image -->\n\n<!-- image -->\n\n\n\nBody 19-\u00ad53.\n")
    assert clean(md) == "## Title\n\n<!-- image -->\n\nBody 19-53.\n"


def test_clean_unescapes_entities_and_is_idempotent():
    md = "Brigham &amp; Women's (p &lt; 0.05, n &gt; 3)\n"
    assert clean(md) == "Brigham & Women's (p < 0.05, n > 3)\n"
    assert clean(clean(md)) == clean(md)


def test_newer_cleanup_recleans_without_converting(repo):
    make_pdf(repo / "files/Doe_SalienceNetwork/publisher.pdf")
    db = Database.load(Paths(repo))
    build(db, lambda: Fake())
    out = repo / "files/Doe_SalienceNetwork" / FILENAME
    # an old file: cleanup 1, with an entity docling left in
    text = out.read_text().replace("cleanup: 2", "cleanup: 1").replace("Body text.", "A &amp; B")
    out.write_text(text)
    res = build(db, lambda: pytest.fail("converter created"))
    assert [i.id for i in res.of("unchanged")] == ["Doe_SalienceNetwork"]
    assert "A & B" in out.read_text() and read_header(out)["cleanup"] == 2
