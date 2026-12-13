"""Files that ship with the tool: the CV layout (assets/cv/<which>/main.typ) and the bundled
fonts (assets/fonts/). A record folder may override either with its own cv/<which>/main.typ or
cv/fonts/."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from acad.paths import Paths


def asset(*parts: str) -> Path:
    return Path(str(files("acad").joinpath("assets", *parts)))


def cv_layout(paths: Paths, which: str) -> Path:
    own = paths.cv / which / "main.typ"
    return own if own.exists() else asset("cv", which, "main.typ")


def fonts(paths: Paths) -> Path:
    own = paths.cv / "fonts"
    return own if own.is_dir() else asset("fonts")
