"""Numbers quoted in CV text (data/facts.yaml). Text writes {{name}} for the value and
{{name.as_of}} for the date it was checked, so a number is updated in one place."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from acad.models.sections import Fact

PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)(\.as_of)?\s*\}\}")


def names_in(text: str) -> set[str]:
    return {m.group(1) for m in PLACEHOLDER.finditer(text)}


def show(fact: Fact, as_of: bool = False) -> str:
    """Plain-text rendering: values with thousands separators; dates as MM/YYYY."""
    if as_of:
        d = fact.as_of
        return f"{d.month:02d}/{d.year}" if d.month else str(d.year)
    value = fact.value
    return f"{value:,}" if isinstance(value, int | float) and not isinstance(value, bool) \
        else str(value)


def fill(text: str, facts: dict[str, Fact]) -> str:
    """Replace every placeholder; raises KeyError for an unknown fact."""
    def repl(m: re.Match[str]) -> str:
        return show(facts[m.group(1)], as_of=bool(m.group(2)))

    return PLACEHOLDER.sub(repl, text)


def strings(obj: Any) -> Iterator[str]:
    """Every string inside a dumped model (dicts, lists, scalars)."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)
