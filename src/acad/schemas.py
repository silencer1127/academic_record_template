"""JSON Schemas for the YAML files, so editors (VS Code + the Red Hat YAML extension, Sublime +
LSP-yaml) can autocomplete fields and flag mistakes while you type. Regenerate with `acad schema`
whenever the models change; a test fails if the committed schemas are stale."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from acad.models.publication import Publication
from acad.models.sections import SECTION_FILES
from acad.models.talk import Talk
from acad.paths import Paths


def build() -> dict[str, tuple[dict[str, Any], str]]:
    """schema file name -> (schema, glob of the YAML files it applies to, relative to the root)."""
    out: dict[str, tuple[dict[str, Any], str]] = {
        "publication.schema.json": (_schema(Publication), "data/publications/*.yaml"),
        "talk.schema.json": (_schema(Talk), "data/talks/*.yaml"),
    }
    for filename, (model, shape) in SECTION_FILES.items():
        schema = _schema(model)
        if shape == "list":
            defs = schema.pop("$defs", None)
            schema = {"type": "array", "items": schema}
            if defs:
                schema["$defs"] = defs
        name = filename.removesuffix(".yaml")
        out[f"{name}.schema.json"] = (schema, f"data/{filename}")
    return out


NAMES_SCHEMA = "people-names.schema.json"


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema(mode="validation")
    _person_names(schema)
    _allow_numbers(schema)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema


def _person_names(node: Any) -> None:
    """Point every person-name field (`PersonName`) at people-names.schema.json, the generated
    list of names in data/people.yaml, so the editor suggests them."""
    if isinstance(node, dict):
        if node.pop("x-person-name", False):
            node.clear()
            node["$ref"] = f"./{NAMES_SCHEMA}"
            return
        for value in node.values():
            _person_names(value)
    elif isinstance(node, list):
        for value in node:
            _person_names(value)


def _allow_numbers(node: Any) -> None:
    """Let plain string fields accept numbers, as the models do (`coerce_numbers_to_str`), so
    `volume: 12` is not flagged by the editor. Strings with a pattern, format or fixed values
    stay strict."""
    if isinstance(node, dict):
        strict = node.keys() & {"pattern", "format", "enum", "const"}
        if node.get("type") == "string" and not strict:
            node["type"] = ["string", "number"]
        for value in node.values():
            _allow_numbers(value)
    elif isinstance(node, list):
        for value in node:
            _allow_numbers(value)


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def write(paths: Paths) -> list[Path]:
    """Write schemas/ and point .vscode/settings.json at them. Returns the files written."""
    folder = paths.root / "schemas"
    folder.mkdir(exist_ok=True)
    written = []
    mapping = {}
    for name, (schema, pattern) in build().items():
        path = folder / name
        path.write_text(render(schema), encoding="utf-8")
        written.append(path)
        mapping[f"./schemas/{name}"] = pattern

    from acad.people import write_names_schema

    written.append(write_names_schema(paths))

    settings_path = paths.root / ".vscode" / "settings.json"
    settings_path.parent.mkdir(exist_ok=True)
    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    settings["yaml.schemas"] = mapping
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    written.append(settings_path)
    return written
