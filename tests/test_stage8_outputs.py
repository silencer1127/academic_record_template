"""Stage 8 outputs: BibTeX (ORCID, Zotero, web), website JSON, sync-web, LLM corpus."""

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from acad.db import Database
from acad.outputs import bibtex, llm, web
from acad.paths import Paths

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
TODAY = dt.date(2026, 11, 21)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "repo"
    shutil.copytree(SAMPLE, dest)
    return dest


def edit(repo: Path, rid: str, old: str, new: str) -> None:
    path = repo / "data/publications" / f"{rid}.yaml"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def db_of(repo: Path) -> Database:
    return Database.load(Paths(repo))


# -- BibTeX -----------------------------------------------------------------------------------

def test_latex_escaping_is_ascii():
    assert bibtex.latex("Ortíz & Söderberg – 50% α_1") == \
        "Ort{\\'\\i}z {\\&} S{\\\"o}derberg -- 50{\\%} {\\ensuremath{\\alpha}}{\\_}1"
    assert bibtex.latex("Raguz̆") == "Raguz"  # a stray combining mark is dropped
    assert bibtex.latex("Raguž").isascii()


def test_utf8_keeps_letters_and_escapes_specials():
    assert bibtex.utf8("Ortíz & co_1 {x}") == "Ortíz \\& co\\_1 \\{x\\}"


@pytest.mark.parametrize("title, out", [
    ("Resting fMRI in ADHD", "Resting {fMRI} in {ADHD}"),
    ("BrainSync at 7T", "{BrainSync} at {7T}"),
    ("Mu{\\~n}oz and X-ray", "Mu{\\~n}oz and X-ray"),  # escapes and plain words untouched
])
def test_title_protection(title, out):
    assert bibtex.protect(title) == out


def test_which_works_are_exported():
    db = Database.load(Paths(SAMPLE))
    _, chosen = bibtex.bibliography(list(db.publications.values()), "orcid")
    # no abstract; the preprint is listed although its paper is out
    assert sorted(p.id for p in chosen) == ["Doe_PhD2019", "Doe_SalienceNetwork",
                                            "Doe_SalienceNetwork_bioRxiv", "Moreau_AttentionHubs"]


def test_since_filters_by_first_appearance():
    db = Database.load(Paths(SAMPLE))
    pubs = list(db.publications.values())
    _, every = bibtex.bibliography(pubs, "orcid")
    _, later = bibtex.bibliography(pubs, "orcid", dt.date(2100, 1, 1))
    assert every and later == []


def test_entries_per_type():
    db = Database.load(Paths(SAMPLE))
    art = bibtex.entry(db.publications["Doe_SalienceNetwork"], "orcid")
    assert art.startswith("@article{Doe_SalienceNetwork,")
    assert "  journal = {NeuroImage}" in art and "  month = dec" in art
    assert "  doi = {10.5555/ni.2021.118758}" in art and "pmid" not in art
    pub = db.publications["Doe_SalienceNetwork"].model_copy(deep=True)
    pub.ids.pmid = "34838949"
    assert "pmid" not in bibtex.entry(pub, "orcid")
    assert "pmid = {34838949}" in bibtex.entry(pub, "web")
    pre = bibtex.entry(db.publications["Doe_SalienceNetwork_bioRxiv"], "zotero")
    assert pre.startswith("@misc{") and "howpublished = {bioRxiv}" in pre
    thesis = bibtex.entry(db.publications["Doe_PhD2019"], "orcid")
    assert thesis.startswith("@phdthesis{") and "school = {" in thesis


def test_conference_paper_entry(repo):
    path = repo / "data/publications/Doe_NLMParameters.yaml"
    path.write_text(
        "id: Doe_NLMParameters\ntype: conference_paper\nstatus: published\n"
        "title: Parameter selection for task fMRI\nauthors:\n  - {name: 'Doe, Jian'}\n"
        "proceedings: {name: IEEE 14th International Symposium on Biomedical Imaging}\n"
        "event: {name: ISBI 2017, city: Melbourne, country: Australia, start: 2017-04-18}\n"
        "pages: 476-480\ndate: {published: 2017-06}\n")
    e = bibtex.entry(db_of(repo).publications["Doe_NLMParameters"], "zotero")
    assert e.startswith("@inproceedings{")
    assert "address = {Melbourne, Australia}" in e and "pages = {476--480}" in e
    assert "title = {Parameter selection for task {fMRI}}" in e


# -- website JSON -----------------------------------------------------------------------------

def build_web(repo: Path) -> dict:
    res = web.build(db_of(repo), repo / "build/web", TODAY)
    return json.loads(res.path.read_text())


def test_web_records_and_fields(repo):
    data = build_web(repo)
    ids = [r["id"] for r in data["publications"]]
    assert "Doe_EXS2021_SalienceNetwork" not in ids  # no abstracts
    assert set(ids) == {"Moreau_AttentionHubs", "Doe_PhD2019", "Doe_SalienceNetwork",
                        "Doe_SalienceNetwork_bioRxiv"}
    rec = next(r for r in data["publications"] if r["id"] == "Doe_SalienceNetwork")
    assert rec["authors"][0] == {"name": "Doe, Jian", "short": "Doe J", "me": True}
    assert rec["citation"]["html"].startswith("<strong>Doe J</strong>")
    assert rec["links"]["doi"] == "https://doi.org/10.5555/ni.2021.118758"
    assert rec["bibtex"].startswith("@article{Doe_SalienceNetwork,")
    assert rec["follows"] == ["Doe_SalienceNetwork_bioRxiv"]
    pre = next(r for r in data["publications"] if r["id"] == "Doe_SalienceNetwork_bioRxiv")
    assert pre["followed_by"] == ["Doe_SalienceNetwork"]


def test_web_excludes_manuscripts(repo):
    edit(repo, "Moreau_AttentionHubs", "status: published", "status: submitted")
    ids = [r["id"] for r in build_web(repo)["publications"]]
    assert "Moreau_AttentionHubs" not in ids


def test_private_fields_never_reach_the_website(repo):
    path = repo / "data/publications/Doe_SalienceNetwork.yaml"
    path.write_text(path.read_text() + "notes: SECRET-NOTE-123\n")
    assert db_of(repo).publications["Doe_SalienceNetwork"].notes == "SECRET-NOTE-123"
    text = (web.build(db_of(repo), repo / "build/web", TODAY).path).read_text()
    assert "SECRET-NOTE-123" not in text and '"notes"' not in text


def test_web_pdf_icon_from_the_manifest(repo):
    out = repo / "build/web"
    out.mkdir(parents=True)
    (out / "pdfs.json").write_text(json.dumps({"generated": "2026-11-21", "papers": {
        "Doe_SalienceNetwork": {"file": "pdfs/Doe_SalienceNetwork.pdf", "source": "publisher"},
        "Moreau_AttentionHubs": {"file": None, "url": "https://pmc.example/x/pdf/"}}}))
    res = web.build(db_of(repo), out, TODAY)
    recs = {r["id"]: r for r in json.loads(res.path.read_text())["publications"]}
    assert not res.pdfs_missing
    assert recs["Doe_SalienceNetwork"]["links"]["pdf"] == "pdfs/Doe_SalienceNetwork.pdf"
    assert recs["Moreau_AttentionHubs"]["links"]["pdf"] == "https://pmc.example/x/pdf/"
    assert "pdf" not in recs["Doe_PhD2019"].get("links", {})


def test_sync_web_copies_changes_and_removes_stale_pdfs(repo, tmp_path):
    src = repo / "build/web"
    (src / "pdfs").mkdir(parents=True)
    (src / "publications.json").write_text("{}")
    (src / "pdfs/A.pdf").write_bytes(b"a")
    (src / "pdfs/B.pdf").write_bytes(b"b")
    site = tmp_path / "site"
    (site / "pdfs").mkdir(parents=True)
    (site / "pdfs/B.pdf").write_bytes(b"b")  # unchanged
    (site / "pdfs/Old.pdf").write_bytes(b"x")  # no longer hosted
    plan = web.sync_plan(src, site, site / "pdfs")
    assert sorted(b.name for _, b in plan.copy) == ["A.pdf", "publications.json"]
    assert [f.name for f in plan.remove] == ["Old.pdf"] and plan.same == 1
    assert (site / "pdfs/Old.pdf").exists()  # planning writes nothing
    web.sync_apply(plan)
    assert sorted(f.name for f in (site / "pdfs").iterdir()) == ["A.pdf", "B.pdf"]
    assert web.sync_plan(src, site, site / "pdfs").copy == []


# -- LLM corpus -------------------------------------------------------------------------------

def test_llm_corpus(repo):
    folder = repo / "files/Doe_SalienceNetwork"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "fulltext.md").write_text("---\nid: Doe_SalienceNetwork\nkey: x\n---\n\nBody\n")
    out = repo / "build/llm"
    (out / "papers").mkdir(parents=True)
    (out / "papers/Stale.md").write_text("old")
    res = llm.build(db_of(repo), out, TODAY)
    assert res.papers == ["Doe_SalienceNetwork"] and res.missing == ["Moreau_AttentionHubs"]
    assert sorted(f.name for f in (out / "papers").iterdir()) == ["Doe_SalienceNetwork.md"]
    index = (out / "index.md").read_text()
    assert "## Conference abstracts (1)" in index and "## Theses (1)" in index
    line = next(ln for ln in index.splitlines() if ln.startswith("- `Doe_SalienceNetwork`"))
    assert "**Doe J**" in line and "[full text](papers/Doe_SalienceNetwork.md)" in line


def test_llm_lists_manuscripts_with_status(repo):
    edit(repo, "Moreau_AttentionHubs", "status: published", "status: submitted")
    llm.build(db_of(repo), repo / "build/llm", TODAY)
    index = (repo / "build/llm/index.md").read_text()
    assert "## Manuscripts" in index and "[submitted]" in index
