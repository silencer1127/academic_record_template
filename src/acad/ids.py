"""ID conventions. IDs are permanent; these patterns apply when they are assigned."""

from __future__ import annotations

import re

_NAME = r"[A-Z][A-Za-z]*"  # first-author surname, ASCII, words joined: VanDyke
_TOPIC = r"[A-Z][A-Za-z0-9]*"  # 1-3 CamelCase keywords: SubcorticalDMN

PATTERNS: dict[str, re.Pattern[str]] = {
    # journal articles, conference papers, books, chapters, other
    "paper": re.compile(rf"^{_NAME}_{_TOPIC}$"),
    # preprints carry the server: Li_JParc_arXiv
    "preprint": re.compile(rf"^{_NAME}_{_TOPIC}_[A-Za-z]+$"),
    # abstracts carry meeting + year: Rivera_EXS2025_NetworkVariability
    "abstract": re.compile(rf"^{_NAME}_[A-Za-z]+\d{{4}}_{_TOPIC}$"),
    # theses: Li_PhD2019
    "thesis": re.compile(rf"^{_NAME}_[A-Za-z]+\d{{4}}$"),
    # talks: Talk_2026_03_11_EXS
    "talk": re.compile(r"^Talk_(\d{4})_(\d{2})_(\d{2})_[A-Za-z0-9]+$"),
}

EXAMPLES = {
    "paper": "Li_SubcorticalDMN",
    "preprint": "Li_JParc_arXiv",
    "abstract": "Rivera_EXS2025_NetworkVariability",
    "thesis": "Li_PhD2019",
    "talk": "Talk_2026_03_11_EXS",
}


def pattern_kind(record_type: str) -> str:
    """Which ID pattern applies to a publication type (or 'talk')."""
    if record_type in ("preprint", "abstract", "thesis", "talk"):
        return record_type
    return "paper"


def check_id(record_id: str, record_type: str) -> str | None:
    """Return an error message if the ID doesn't follow the convention for its type, else None."""
    kind = pattern_kind(record_type)
    if not PATTERNS[kind].match(record_id):
        return (
            f"ID {record_id!r} does not follow the {kind} pattern "
            f"(e.g. {EXAMPLES[kind]!r}; ASCII letters/digits only)"
        )
    return None


def talk_id_date(record_id: str) -> tuple[int, int, int] | None:
    m = PATTERNS["talk"].match(record_id)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None
