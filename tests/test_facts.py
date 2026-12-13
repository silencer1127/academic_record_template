"""Facts quoted in CV text: placeholders, rendering, and the validator check."""

import shutil
from pathlib import Path

import pytest

from acad.db import Database
from acad.facts import fill, names_in
from acad.models.sections import Fact, Facts
from acad.paths import Paths
from acad.validate import validate

SAMPLE = Path(__file__).parent / "fixtures" / "sample"

FACTS = {
    "downloads": Fact(value=1200, as_of="2026-11", about="ExampleTool downloads"),
    "users": Fact(value=70000, as_of=2025, about="FreeSurfer users"),
}


def test_fill_values_and_dates():
    text = ("over {{downloads}} times (as of {{ downloads.as_of }}); "
            "~{{users}} users ({{users.as_of}})")
    assert fill(text, FACTS) == "over 1,200 times (as of 11/2026); ~70,000 users (2025)"
    assert names_in(text) == {"downloads", "users"}


def test_fill_unknown_name_raises():
    with pytest.raises(KeyError):
        fill("{{nope}}", FACTS)


def test_fact_names_must_be_snake_case():
    with pytest.raises(ValueError):
        Facts.model_validate({"tool-downloads": {"value": 1, "as_of": 2026, "about": "x"}})


def test_validator_flags_undefined_fact(tmp_path: Path):
    repo = tmp_path / "repo"
    shutil.copytree(SAMPLE, repo)
    data = repo / "data"
    (data / "facts.yaml").write_text("downloads:\n  value: 1200\n  as_of: 2026-11\n  about: x\n")
    (data / "innovations.yaml").write_text(
        "- kind: technological\n  start: 2018\n  title: T\n"
        "  description: used {{downloads}} and {{downlods}} times\n")
    messages = [i.message for i in validate(Database.load(Paths(repo)))]
    assert messages == ["{{downlods}} is not defined in facts.yaml"]
