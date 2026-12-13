"""Expected PDF variants and the missing-files report."""

import datetime as dt
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from acad.cli import app
from acad.db import Database
from acad.files import expected_variants, missing_files
from acad.paths import Paths

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "repo"
    shutil.copytree(SAMPLE, dest)
    return dest


def pdf(repo: Path, rid: str, name: str) -> None:
    folder = repo / "files" / rid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"%PDF")


def test_expected_variants_by_type():
    db = Database.load(Paths(SAMPLE))
    exp = {rid: expected_variants(p) for rid, p in db.publications.items()}
    assert exp["Doe_SalienceNetwork"] == ["publisher"]  # every published paper
    assert exp["Moreau_AttentionHubs"] == ["publisher"]  # OA not checked yet
    assert exp["Doe_EXS2021_SalienceNetwork"] == ["abstract"]  # oral, so no poster
    assert exp["Doe_SalienceNetwork_bioRxiv"] == ["author"]
    assert exp["Doe_PhD2019"] == ["author"]


def test_web_needs(repo):
    path = repo / "data/publications/Moreau_AttentionHubs.yaml"
    path.write_text(path.read_text().replace("ids: {doi: 10.5555/hbm.70352", "ids: {doi: "
                                             "10.5555/hbm.70352, pmcid: PMC42") +
                    "oa: {status: green, embargo: 0}\n")
    pdf(repo, "Moreau_AttentionHubs", "publisher.pdf")
    today = dt.date(2026, 11, 21)

    def row():
        rows = missing_files(Database.load(Paths(repo)), today=today)
        return next((r for r in rows if r.id == "Moreau_AttentionHubs"), None)

    r = row()  # green: no author.pdf (warning), so the PMC copy is needed (missing)
    assert (r.missing, r.warnings) == (["pmc.pdf"], ["author.pdf"])
    assert "https://pmc.ncbi.nlm.nih.gov/articles/PMC42/pdf/" in r.notes[1]
    pdf(repo, "Moreau_AttentionHubs", "pmc.pdf")
    assert row().missing == [] and row().warnings == ["author.pdf"]
    pdf(repo, "Moreau_AttentionHubs", "author.pdf")
    assert row() is None
    # closed: the PMC copy is linked, not hosted, so nothing is needed
    path.write_text(path.read_text().replace("{status: green, embargo: 0}", "{status: closed}"))
    (repo / "files/Moreau_AttentionHubs/publisher.pdf").unlink()
    assert row().missing == ["publisher.pdf"]  # the archive copy, as for every paper


def test_manuscripts_need_nothing(repo):
    path = repo / "data/publications/Moreau_AttentionHubs.yaml"
    path.write_text(path.read_text().replace("status: published", "status: submitted"))
    db = Database.load(Paths(repo))
    assert expected_variants(db.publications["Moreau_AttentionHubs"]) == []


def test_missing_files_and_filters(repo):
    pdf(repo, "Doe_SalienceNetwork", "publisher.pdf")
    pdf(repo, "Doe_PhD2019", "author.pdf")
    db = Database.load(Paths(repo))
    ids = {r.id for r in missing_files(db)}
    assert ids == {"Moreau_AttentionHubs", "Doe_EXS2021_SalienceNetwork",
                   "Doe_SalienceNetwork_bioRxiv"}
    assert {r.id for r in missing_files(db, variant="author")} == {"Doe_SalienceNetwork_bioRxiv"}
    assert {r.id for r in missing_files(db, pub_type="abstract")} == {
        "Doe_EXS2021_SalienceNetwork"}


def test_cli_files_missing_writes_reports(repo):
    result = runner.invoke(app, ["files", "missing", "--root", str(repo)])
    assert result.exit_code == 0, result.output
    assert "5 files missing, 0 warnings" in result.output
    md = (repo / "build/reports/missing-files.md").read_text()
    csv_text = (repo / "build/reports/missing-files.csv").read_text()
    assert "`Doe_PhD2019`" in md and "https://doi.org/10.5555/hbm.70352" in md
    assert csv_text.splitlines()[0] == "id,type,year,missing,warning,title,link,notes"


def test_cli_files_missing_rejects_unknown_variant(repo):
    result = runner.invoke(app, ["files", "missing", "--root", str(repo), "--variant", "x"])
    assert result.exit_code != 0
