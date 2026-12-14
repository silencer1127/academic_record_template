from pathlib import Path

import pytest
from typer.testing import CliRunner

from acad import __version__
from acad.cli import app, run
from acad.paths import NotARecord, Paths, find_root

runner = CliRunner()


SAMPLE = Path(__file__).parent / "fixtures" / "sample"


def test_find_root_from_a_subfolder():
    assert find_root(SAMPLE / "data" / "publications") == SAMPLE.resolve()


def test_find_root_outside_a_record(tmp_path):
    with pytest.raises(NotARecord, match="acad init"):
        find_root(tmp_path)


def test_command_outside_a_record_prints_one_line(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["acad", "info"])
    with pytest.raises(SystemExit) as exit_:
        run()
    assert exit_.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("Not inside an academic record folder") and "Traceback" not in err
    assert err.count("\n") == 1


def test_paths_layout():
    paths = Paths(find_root(SAMPLE))
    assert paths.publications == paths.root / "data" / "publications"
    assert paths.files == paths.root / "files"


def test_info_command():
    result = runner.invoke(app, ["info", "--root", str(SAMPLE)])
    assert result.exit_code == 0
    assert f"acad {__version__}" in result.output


def test_build_md_without_docling_names_both_fixes(monkeypatch):
    monkeypatch.setattr("acad.outputs.fulltext.docling_available", lambda: False)
    result = runner.invoke(app, ["build", "md", "--root", str(SAMPLE)])
    assert result.exit_code == 1
    assert "uv tool install --force" in result.output
    assert "acad[pdf2md]" in result.output
    assert "uv sync --extra pdf2md" in result.output
