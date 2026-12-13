"""Write citation runs (acad.cite) as plain text, Typst markup, or HTML, with escaping."""

from __future__ import annotations

import html
import re

from acad.cite import Run

# Characters with a markup meaning in Typst. Escaped with a backslash everywhere; quotes are
# left alone so Typst still typesets them as curly quotes.
_TYPST_SPECIAL = re.compile(r"([\\#*_`$<>@\[\]~/=+\-])")


_RANGE_DASH = re.compile(r"(?<=\d)\u2013(?=\d)")


def typst_escape(text: str) -> str:
    """Escape markup characters; keep numeric ranges (117–31) from breaking at the dash."""
    return _RANGE_DASH.sub("\u2013\u2060", _TYPST_SPECIAL.sub(r"\\\1", text))


def typst_string(text: str) -> str:
    """A Typst string literal, e.g. for link targets."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def plain(runs: list[Run]) -> str:
    return "".join(r.text for r in runs)


def typst(runs: list[Run]) -> str:
    out = []
    for r in runs:
        text = typst_escape(r.text)
        if r.style == "bold":
            out.append(f"#strong[{text}]")
        elif r.style == "sup":
            out.append(f"#super[{text}]")
        else:
            out.append(text)
    return "".join(out)


def typst_link(url: str) -> str:
    return f"#link({typst_string(url)})"


def html_runs(runs: list[Run]) -> str:
    out = []
    for r in runs:
        text = html.escape(r.text, quote=False)
        if r.style == "bold":
            out.append(f"<strong>{text}</strong>")
        elif r.style == "sup":
            out.append(f"<sup>{text}</sup>")
        else:
            out.append(text)
    return "".join(out)


def markdown(runs: list[Run]) -> str:
    """Markdown for LLM files: bold as **…**, superscripts as <sup>…</sup>."""
    out = []
    for r in runs:
        text = r.text.replace("*", r"\*") if r.style != "sup" else r.text
        if r.style == "bold":
            out.append(f"**{text}**")
        elif r.style == "sup":
            out.append(f"<sup>{text}</sup>")
        else:
            out.append(text)
    return "".join(out)
