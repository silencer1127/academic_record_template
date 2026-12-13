from pathlib import Path

import pytest
from typer.testing import CliRunner

from acad.cli import app
from acad.paths import Paths, find_root

runner = CliRunner()


SAMPLE = Path(__file__).parent / "fixtures" / "sample"


def test_find_root_from_a_subfolder():
    assert find_root(SAMPLE / "data" / "publications") == SAMPLE.resolve()


def test_find_root_outside_a_record(tmp_path):
    with pytest.raises(FileNotFoundError, match="acad init"):
        find_root(tmp_path)


def test_paths_layout():
    paths = Paths(find_root(SAMPLE))
    assert paths.publications == paths.root / "data" / "publications"
    assert paths.files == paths.root / "files"


def test_info_command():
    result = runner.invoke(app, ["info", "--root", str(SAMPLE)])
    assert result.exit_code == 0
    assert "acad 0.1.0" in result.output
