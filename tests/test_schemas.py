import json
import shutil
from pathlib import Path

import pytest

from acad.assets import asset
from acad.paths import Paths
from acad.schemas import build, render, write


@pytest.fixture(scope="module")
def ROOT(tmp_path_factory) -> Path:
    """A copy of the example record with its schemas written by `acad schema`."""
    root = tmp_path_factory.mktemp("example") / "record"
    shutil.copytree(asset("example"), root)
    write(Paths(root))
    return root


def test_schemas_are_written(ROOT):
    for name, (schema, _pattern) in build().items():
        assert (ROOT / "schemas" / name).read_text() == render(schema)


def test_vscode_mapping_covers_every_schema(ROOT):
    settings = json.loads((ROOT / ".vscode" / "settings.json").read_text())
    mapped = {Path(k).name for k in settings["yaml.schemas"]}
    assert mapped == set(build())


def test_private_fields_are_marked():
    funding = build()["funding.schema.json"][0]
    props = funding["items"]["properties"]
    assert props["direct_costs"].get("private") is True
    assert "private" not in props["title"]


def _type_errors(value, schema, defs, where):
    """Type-only JSON Schema check (refs, anyOf/oneOf/allOf, type, properties, items): enough to
    catch the editor flagging values the models accept, without a jsonschema dependency."""
    import datetime

    if schema.get("$ref", "").startswith("./"):
        return []  # another schema file (people-names: suggestions only, any text is accepted)
    if "$ref" in schema:
        schema = defs[schema["$ref"].rsplit("/", 1)[-1]]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            branches = [_type_errors(value, s, defs, where) for s in schema[key]]
            return [] if any(not b for b in branches) else [f"{where}: no {key} branch matches"]
    errors = [e for s in schema.get("allOf", []) for e in _type_errors(value, s, defs, where)]
    kinds = {bool: "boolean", int: "integer", float: "number", str: "string", type(None): "null",
             dict: "object", list: "array", datetime.date: "string"}
    kind = next((k for t, k in kinds.items() if isinstance(value, t)), "?")
    allowed = schema.get("type")
    allowed = {allowed} if isinstance(allowed, str) else set(allowed or [])
    if kind == "integer" and "number" in allowed:
        allowed.add("integer")
    if allowed and kind not in allowed:
        return [*errors, f"{where}: {kind} {value!r} not in {sorted(allowed)}"]
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errors += _type_errors(v, props[k], defs, f"{where}.{k}")
    elif isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            errors += _type_errors(v, schema["items"], defs, f"{where}[{i}]")
    return errors


def test_data_matches_schema_types(ROOT):
    """What the editor checks (schemas/) must agree with what the models accept (data/)."""
    from acad.yamlio import load

    errors = []
    for _name, (schema, pattern) in build().items():
        for path in sorted(ROOT.glob(pattern)):
            data = load(path)
            if data is None:  # an empty file (comments only) means no entries
                continue
            errors += _type_errors(data, schema, schema.get("$defs", {}), path.name)
    assert not errors, "\n".join(errors[:20])


def test_person_name_fields_suggest_names(ROOT):
    """Person-name fields point at the generated list of names in data/people.yaml."""
    text = (ROOT / "schemas" / "publication.schema.json").read_text()
    assert text.count('"$ref": "./people-names.schema.json"') >= 3  # author, presenter, thesis
    names = json.loads((ROOT / "schemas" / "people-names.schema.json").read_text())
    assert names["type"] == "string" and isinstance(names["examples"], list)
