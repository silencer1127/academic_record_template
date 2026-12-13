"""Harvard CV data rules (acad.outputs.harvard) and the build command."""

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from acad.cli import app
from acad.db import Database
from acad.models.common import PartialDate
from acad.models.publication import Publication
from acad.models.sections import Grant
from acad.models.talk import Talk
from acad.outputs.harvard import HarvardConfig, HarvardCV, count, join_list, mmyy, span
from acad.paths import Paths

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = Path(__file__).parent / "fixtures" / "sample"
TODAY = dt.date(2026, 11, 19)
runner = CliRunner()


def d(text):
    return PartialDate.parse(text)


@pytest.fixture
def db() -> Database:
    return Database.load(Paths(SAMPLE))


def add(db: Database, **fields) -> Publication:
    base = {"type": "abstract", "status": "published", "title": "T",
            "authors": [{"name": "Doe, Jian"}],
            "event": {"name": "Meeting"}, "date": {"published": 2025}}
    base.update(fields)
    pub = Publication.model_validate(base)
    db.publications[pub.id] = pub
    return pub


def test_dates():
    assert mmyy(d("2019-06")) == "06/19"
    assert mmyy(d("2019")) == "2019"
    assert span(d("2019-06"), d("2020-10")) == "06/19 – 10/20"
    assert span(d("2026-07"), None) == "07/26 –"
    assert span(d("2018-11"), d("2018-11")) == "11/18"


def test_words():
    assert count(1, "abstract") == "one abstract"
    assert count(3, "journal/conference publication") == "three journal/conference publications"
    assert join_list(["a"]) == "a"
    assert join_list(["a", "b"]) == "a and b"
    assert join_list(["a", "b", "c"]) == "a, b, and c"


def test_abstract_filter(db: Database):
    cv = HarvardCV(db, HarvardConfig(abstract_window_years=3), TODAY)
    add(db, id="A_Recent", date={"published": 2024})
    add(db, id="A_Old", date={"published": 2020})
    add(db, id="A_OldAward", date={"published": 2019}, awards=["Best Abstract"])
    add(db, id="A_Oral", date={"published": 2025})
    db.talks["Talk_2025_06_01_X"] = Talk.model_validate({
        "id": "Talk_2025_06_01_X", "date": "2025-06-01", "title": "T", "kind": "selected_oral",
        "scope": "international", "invited": False, "based_on": ["A_Oral"]})
    ids = [p.id for p in cv.abstracts()]
    # Doe_EXS2021_SalienceNetwork is followed by a published paper, so it is left out.
    assert ids == ["A_OldAward", "A_Recent"]


def test_preprint_filter(db: Database):
    cv = HarvardCV(db, HarvardConfig(), TODAY)
    add(db, id="P_Alone_bioRxiv", type="preprint", status="posted", event=None,
        server={"name": "bioRxiv"})
    assert [p.id for p in cv.preprints()] == ["P_Alone_bioRxiv"]  # the followed one is dropped
    cv = HarvardCV(db, HarvardConfig(preprint_window_years=0), TODAY)
    assert cv.preprints() == []


def test_mentee_counts(db: Database):
    cv = HarvardCV(db, today=TODAY)
    patel = next(m for m in db.mentees if m.id == "Patel_William")
    assert cv.mentee_counts(patel) == "One journal/conference publication."
    add(db, id="M_Sub", type="journal_article", status="submitted", event=None,
        authors=[{"name": "Patel, William H.", "mentee": True}], date={})
    add(db, id="M_Abs", authors=[{"name": "Patel, William H.", "mentee": True}])
    add(db, id="M_AbsSub", status="submitted", date={},
        authors=[{"name": "Patel, William H.", "mentee": True}])  # not a manuscript
    add(db, id="M_Prep", type="journal_article", status="in_preparation", event=None, date={},
        authors=[{"name": "Patel, William H.", "mentee": True}])
    assert cv.mentee_counts(patel) == ("One journal/conference publication, one abstract, "
                                        "one manuscript submitted, and one manuscript in "
                                        "preparation.")


def test_grant_rows():
    co = Grant(title="G", agency="NIH", number="R01-X", role="Co-Investigator",
               pi=["Okafor", "Bolt"], start="2024-07", end="2029-06", direct_costs=5)
    date, cell = HarvardCV.grant_row(co)
    assert date == "07/24 – 06/29"
    assert "#strong[Co\\-Investigator] (MPI: Okafor, Bolt)" in cell
    assert "$" not in cell  # costs only for PI roles
    pi = Grant(title="G", agency="NIH", mechanism="R01", role="Principal Investigator",
               status="submitted", start="2027-04", direct_costs=4053260, costs_note="anticipated",
               review="Score 30", status_note="NOA pending")
    _, cell = HarvardCV.grant_row(pi)
    assert "(\\$4,053,260 anticipated)" in cell
    assert cell.endswith("Score 30, NOA pending")


def test_talk_rows():
    seminar = Talk.model_validate({
        "id": "Talk_2023_03_13_ExampleLab", "date": "2023-03-13", "title": "Network mapping",
        "kind": "seminar", "series": "Example speaker series",
        "host": "Example Imaging Lab", "institution": "Example Hospital",
        "location": {"city": "Springfield", "region": "MA"}, "scope": "local"})
    assert HarvardCV.talk_row(seminar) == ["2023", "Network mapping \\ Example speaker "
                                           "series \\ Example Imaging Lab, "
                                           "Example Hospital."]
    oral = Talk.model_validate({
        "id": "Talk_2018_04_05_EXSYM", "date": "2018-04-05", "title": "Filtering",
        "kind": "selected_oral", "event": "Example Symposium", "event_abbrev": "EXSYM",
        "recognition": "finalist for an example award", "status": "scheduled",
        "location": {"city": "Washington", "region": "DC", "country": "USA"},
        "scope": "international", "invited": False})
    assert HarvardCV.talk_row(oral)[1] == (
        "(Scheduled) Filtering \\ Selected oral presentation and finalist for an example "
        "award \\ Example Symposium (EXSYM), Washington, DC.")


def test_empty_sections_hidden_and_config(db: Database):
    data = HarvardCV(db, HarvardConfig(), TODAY).build()
    keys = [s["key"] for s in data["sections"]]
    assert "education" in keys and "honors" not in keys  # the sample has no honors
    for s in data["sections"]:
        assert s["blocks"] or s["extra"]
    data = HarvardCV(db, HarvardConfig(sections={"education": False}), TODAY).build()
    assert "education" not in [s["key"] for s in data["sections"]]
    assert data["meta"]["date_prepared"] == "November 19, 2026"


def test_build_cv_data_only(tmp_path: Path):
    repo = tmp_path / "repo"
    shutil.copytree(SAMPLE, repo)
    result = runner.invoke(app, ["build", "cv", "harvard", "--root", str(repo), "--data-only",
                                 "--date", "2026-11-19"])
    assert result.exit_code == 0, result.output
    data = json.loads((repo / "build" / "cv" / "harvard-data.json").read_text())
    assert data["numbers"]["journal"] == 2


@pytest.mark.skipif(shutil.which("typst") is None, reason="typst not installed")
def test_build_cv_pdf(tmp_path: Path):
    repo = tmp_path / "repo"
    shutil.copytree(SAMPLE, repo)
    (repo / "cv" / "harvard").mkdir(parents=True)
    # A narrative quoting a fact the sample doesn't define: the build must refuse.
    (repo / "cv" / "harvard" / "narrative.typ").write_text("#facts.no_such_fact.value\n")
    result = runner.invoke(app, ["build", "cv", "harvard", "--root", str(repo)])
    assert result.exit_code == 1
    (repo / "cv" / "harvard" / "narrative.typ").write_text("Journals: #numbers.journal.\n")
    result = runner.invoke(app, ["build", "cv", "harvard", "--root", str(repo)])
    assert result.exit_code == 0, result.output
    assert (repo / "build" / "cv" / "harvard.pdf").stat().st_size > 10_000
