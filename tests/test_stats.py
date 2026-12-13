"""Statistics: career stages, authorship roles, mentee counts, citation snapshots, computed
facts, the report writers."""

import datetime as dt
import shutil
from pathlib import Path

import httpx
import pytest

from acad.db import Database
from acad.enrich.http import Http
from acad.models.common import Author
from acad.paths import Paths
from acad.stats import metrics
from acad.stats.core import (
    Chart,
    Context,
    Section,
    Table,
    career_stages,
    cited_works,
    h_index,
    i10_index,
    mentee_output,
    my_role,
    run_all,
    stage_of,
)
from acad.stats.facts import computed_facts
from acad.stats.writers import html, markdown, wrap
from acad.validate import validate

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
TODAY = dt.date(2026, 11, 21)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("ACAD_CONTACT_EMAIL", "test@example.org")
    dest = tmp_path / "repo"
    shutil.copytree(SAMPLE, dest)
    (dest / "data/education.yaml").write_text(
        "- {end: 2011-07, degree: B.E., field: EE, institution: ACU}\n"
        "- {end: 2016-05, degree: M.S., field: Math, institution: BTU}\n"
        "- {end: 2019-05, degree: Ph.D., field: EE, institution: BTU}\n")
    (dest / "data/training.yaml").write_text(
        "- {start: 2019-06, end: 2024-05, title: Research Fellow, institution: GHO}\n")
    (dest / "data/appointments.yaml").write_text(
        "- {kind: faculty, start: 2024-06, title: Instructor, institution: DMS}\n"
        "- {kind: hospital, start: 2024-06, title: Assistant Investigator, institution: GHO}\n")
    return dest


def db_of(repo: Path) -> Database:
    return Database.load(Paths(repo))


def test_career_stages(repo):
    stages = career_stages(db_of(repo))
    # the M.S. on the way to the Ph.D. at the same school merges into it; hospital
    # appointments are not stages
    assert [(s.label, s.start, s.end) for s in stages] == [
        ("B.E. student, ACU", None, dt.date(2011, 7, 31)),
        ("Ph.D. student, BTU", dt.date(2011, 8, 1), dt.date(2019, 5, 31)),
        ("Research Fellow, GHO", dt.date(2019, 6, 1), dt.date(2024, 5, 31)),
        ("Instructor, DMS", dt.date(2024, 6, 1), None)]
    assert stage_of(stages, dt.date(2021, 12, 1)).label == "Research Fellow, GHO"


@pytest.mark.parametrize("names, equal, role", [
    (["Doe, Jian", "B, X"], {}, "first"),
    (["Doe, Jian"], {}, "first"),  # sole author
    (["A, X", "Doe, Jian", "B, X"], {0: "first", 1: "first"}, "first"),
    (["A, X", "B, X", "Doe, Jian"], {}, "senior"),
    (["A, X", "Doe, Jian", "B, X"], {1: "senior", 2: "senior"}, "senior"),
    (["A, X", "Doe, Jian", "B, X"], {}, "middle"),
    (["A, X", "B, X"], {}, None),
])
def test_my_role(names, equal, role):
    db = Database.load(Paths(SAMPLE))
    pub = db.publications["Doe_SalienceNetwork"].model_copy(deep=True)
    pub.authors = [Author(name=n, equal=equal.get(i)) for i, n in enumerate(names)]
    assert my_role(db, pub) == role


def test_h_and_i10():
    assert h_index([10, 8, 5, 4, 3]) == 4
    assert h_index([]) == 0
    assert i10_index([10, 9, 25]) == 2


def test_mentee_output_matches_the_cv(repo):
    db = db_of(repo)
    moreau = next(m for m in db.mentees if m.id == "Moreau_Morgan")
    out = mentee_output(db, moreau)
    assert (out.papers, out.first_author) == (1, 1)
    assert out.ids == ["Moreau_AttentionHubs"]


# -- snapshots --------------------------------------------------------------------------------

WORKS = {
    "10.5555/ni.2021.118758": {"id": "https://openalex.org/W1", "cited_by_count": 40,
                                         "counts_by_year": [{"year": 2025, "cited_by_count": 30},
                                                            {"year": 2024,
                                                             "cited_by_count": 10}]},
    "10.5555/hbm.70352": {"id": "https://openalex.org/W2", "cited_by_count": 3,
                          "counts_by_year": [{"year": 2026, "cited_by_count": 3}]},
}


def mock_http(repo: Path, seen: list) -> Http:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/works":
            dois = request.url.params["filter"].removeprefix("doi:").split("|")
            res = [{**WORKS[d], "doi": f"https://doi.org/{d}"} for d in dois if d in WORKS]
            return httpx.Response(200, json={"results": res})
        if request.url.path.startswith("/authors/orcid:"):
            return httpx.Response(200, json={
                "id": "https://openalex.org/A9", "works_count": 5, "cited_by_count": 44,
                "summary_stats": {"h_index": 2, "i10_index": 1},
                "counts_by_year": [{"year": 2025, "cited_by_count": 30}]})
        return httpx.Response(404)
    return Http(repo, transport=httpx.MockTransport(handler), refresh=True)


def test_fetch_save_load(repo):
    seen: list = []
    snap = metrics.fetch(db_of(repo), mock_http(repo, seen), TODAY)
    assert len([r for r in seen if r.url.path == "/works"]) == 1  # one batched request
    assert snap.works["Doe_SalienceNetwork"].cited_by == 40
    assert snap.works["Doe_SalienceNetwork"].by_year == {2025: 30, 2024: 10}
    assert snap.author["h_index"] == 2 and snap.not_found == []
    path = metrics.save(snap, repo / "data/metrics")
    assert path.name == "openalex-2026-11-21.yaml"
    back = metrics.load(path)
    assert back.date == TODAY and back.works == snap.works and back.author == snap.author
    assert metrics.snapshots(repo / "data/metrics")[0].date == TODAY


def snap(works: dict[str, tuple[str, int]], day=TODAY) -> metrics.Snapshot:
    return metrics.Snapshot(day, {k: metrics.WorkCount(w, n, {2025: n})
                                  for k, (w, n) in works.items()})


def test_preprint_citations_join_the_paper_once(repo):
    db = db_of(repo)
    units = {u.id: u for u in cited_works(db, snap({"Doe_SalienceNetwork": ("W1", 40),
                                                     "Doe_SalienceNetwork_bioRxiv": ("W5", 7),
                                                     "Doe_EXS2021_SalienceNetwork": ("W6", 2)}))}
    assert set(units) == {"Doe_SalienceNetwork"}  # the abstract is left out
    assert units["Doe_SalienceNetwork"].cited_by == 47
    assert units["Doe_SalienceNetwork"].merged == ["Doe_SalienceNetwork_bioRxiv"]
    # OpenAlex already merged the two (same work ID): not added twice
    same = cited_works(db, snap({"Doe_SalienceNetwork": ("W1", 40),
                                 "Doe_SalienceNetwork_bioRxiv": ("W1", 40)}))
    assert same[0].cited_by == 40


# -- facts and reports ------------------------------------------------------------------------

def test_computed_facts(repo):
    db = db_of(repo)
    facts = computed_facts(db, TODAY)
    assert facts["papers_total"].value == 2 and facts["papers_first_author"].value == 1
    assert facts["papers_senior_author"].value == 1  # co-senior on Moreau
    assert "h_index" not in facts  # no snapshot yet
    metrics.save(snap({"Doe_SalienceNetwork": ("W1", 40), "Moreau_AttentionHubs": ("W2", 12)}),
                 repo / "data/metrics")
    facts = computed_facts(db_of(repo), TODAY)
    assert (facts["citations_total"].value, facts["h_index"].value,
            facts["i10_index"].value) == (52, 2, 2)
    assert "papers_total" in db.facts  # CV text can quote them


def test_a_hand_fact_may_not_shadow_a_computed_one(repo):
    (repo / "data/facts.yaml").write_text(
        "papers_total: {value: 99, as_of: 2026-01, about: typed by hand}\n")
    issues = validate(db_of(repo))
    assert any("papers_total is computed" in i.message for i in issues)


def test_reports_and_writers(repo):
    db = db_of(repo)
    metrics.save(snap({"Doe_SalienceNetwork": ("W1", 40)}, dt.date(2026, 1, 1)),
                 repo / "data/metrics")
    metrics.save(snap({"Doe_SalienceNetwork": ("W1", 55)}), repo / "data/metrics")
    ctx = Context(db, TODAY, metrics.snapshots(repo / "data/metrics"))
    sections = run_all(ctx)
    assert [s.key for s in sections] == ["authorship", "mentees", "citations", "facts"]
    cit = next(s for s in sections if s.key == "citations")
    per_work = cit.tables[1]
    assert per_work.rows[0][:5] == ["Doe_SalienceNetwork", 2021, "journal article", 55, 15]
    md = markdown(sections, TODAY)
    assert "## Authorship by career stage" in md and "{{papers_total}}" in md
    page = html(sections, TODAY, "Jian Doe")
    assert page.startswith("<!doctype html>") and "<svg" in page
    assert "http://" not in page and "https://" not in page  # self-contained


def test_citations_without_a_snapshot(repo):
    sections = run_all(Context(db_of(repo), TODAY, []))
    cit = next(s for s in sections if s.key == "citations")
    assert "acad metrics" in cit.intro and not cit.tables


def test_writer_escapes_and_wraps():
    s = Section("x", "A <b>", "Use `{{x}}`", [Table(["c"], [["<script>"]])],
                [Chart("t", ["Staff Scientist"], {"v": [1.0]})])
    page = html([s], TODAY, "N")
    assert "<script>" not in page.split("<main>")[1].split("<script>")[0]
    assert "&lt;script&gt;" in page and "<code>{{x}}</code>" in page
    assert wrap("Staff Scientist", 9) == ["Staff", "Scientist"]
