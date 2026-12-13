from pathlib import Path

from typer.testing import CliRunner

from acad.cli import app
from acad.db import Database
from acad.outputs.harvard import HarvardCV, load_config
from acad.paths import Paths
from acad.validate import validate

runner = CliRunner()


def test_empty_record(tmp_path: Path):
    root = tmp_path / "record"
    result = runner.invoke(app, ["init", str(root)])
    assert result.exit_code == 0, result.output
    for rel in ("data/profile.yaml", "data/people.yaml", "cv/harvard/config.yaml",
                "cv/harvard/narrative.typ", ".gitignore", ".env.example",
                "schemas/publication.schema.json", ".vscode/settings.json"):
        assert (root / rel).is_file(), rel
    issues = validate(Database.load(Paths(root)))
    assert not [i for i in issues if i.level == "error"], issues


def test_refuses_an_existing_record(tmp_path: Path):
    root = tmp_path / "record"
    assert runner.invoke(app, ["init", str(root)]).exit_code == 0
    result = runner.invoke(app, ["init", str(root), "--example"])
    assert result.exit_code == 1 and "already exists" in result.output


def test_example_record_is_clean_and_builds(tmp_path: Path):
    root = tmp_path / "record"
    assert runner.invoke(app, ["init", str(root), "--example"]).exit_code == 0
    db = Database.load(Paths(root))
    assert validate(db) == []
    cv = HarvardCV(db, load_config(root / "cv" / "harvard" / "config.yaml"), None,
                   root / "cv" / "harvard")
    sections = {s["key"] for s in cv.build()["sections"]}
    assert {"education", "funding", "scholarship", "narrative"} <= sections
