"""YAML reading/writing that keeps comments, key order and line numbers (ruamel round-trip)."""

from __future__ import annotations

from collections.abc import Sequence
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq


def _yaml(flush: bool = False) -> YAML:
    y = YAML(typ="rt")
    y.preserve_quotes = True
    y.width = 1_000_000  # never wrap: a title or abstract stays on one line
    if flush:  # a top-level list starting at column 0 ("- name: ..."), as in people.yaml
        y.indent(mapping=2, sequence=2, offset=0)
    else:
        y.indent(mapping=2, sequence=4, offset=2)
    return y


def load(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return _yaml().load(fh)


def dump(data: Any, path: Path, flush: bool = False) -> None:
    with path.open("w", encoding="utf-8") as fh:
        _yaml(flush).dump(data, fh)


def dumps(data: Any, flush: bool = False) -> str:
    buf = StringIO()
    _yaml(flush).dump(data, buf)
    return buf.getvalue()


def line_of(data: Any, loc: Sequence[int | str]) -> int | None:
    """1-based line of the deepest element of `loc` that can be located in round-trip data."""
    line: int | None = None
    node = data
    for key in loc:
        try:
            if isinstance(node, CommentedMap) and key in node:
                line = node.lc.key(key)[0] + 1
                node = node[key]
            elif isinstance(node, CommentedSeq) and isinstance(key, int) and key < len(node):
                line = node.lc.item(key)[0] + 1
                node = node[key]
            else:
                break
        except (KeyError, IndexError, TypeError, AttributeError):
            break
    if line is None and isinstance(data, (CommentedMap, CommentedSeq)):
        line = data.lc.line + 1
    return line
