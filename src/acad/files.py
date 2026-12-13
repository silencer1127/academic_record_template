"""Per-record file conventions in files/<ID>/."""

from __future__ import annotations

import csv
import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from acad.webcopy import web_pdf

if TYPE_CHECKING:
    from acad.db import Database
    from acad.models.publication import Publication

# Files you provide.
SOURCE_VARIANTS = ("publisher", "author", "pmc", "abstract", "poster", "slides", "supp")
# Files the tool generates.
GENERATED_FILES = ("web.pdf", "fulltext.md", ".cache.json")
GENERATED_DIRS = ("fulltext_assets",)

_SOURCE_RE = re.compile(r"^(publisher|author|pmc|abstract|poster|slides)\.pdf$|^supp(-\d+)?\.pdf$")


def is_known_file(name: str) -> bool:
    return bool(_SOURCE_RE.match(name)) or name in GENERATED_FILES or name == ".DS_Store"


def variant_of(name: str) -> str | None:
    """'supp-2.pdf' -> 'supp', 'author.pdf' -> 'author', unknown -> None."""
    m = _SOURCE_RE.match(name)
    if not m:
        return None
    return m.group(1) or "supp"


# ---------------------------------------------------------------------------------------------
# Missing-PDF report: which source variants each record should have.
# ---------------------------------------------------------------------------------------------

PAPER_TYPES = ("journal_article", "conference_paper")
OTHER_PUBLISHED_TYPES = ("book", "chapter", "other")


def expected_variants(pub: Publication) -> list[str]:
    """Source PDFs every record of its kind should have (your archive); talks, manuscripts and
    on_hold items need none. What the website's PDF icon needs on top is in `needs`."""
    if pub.type in PAPER_TYPES and pub.status == "published":
        return ["publisher"]
    if pub.type in OTHER_PUBLISHED_TYPES and pub.status == "published":
        return ["publisher"]
    if pub.type == "preprint" and pub.status == "posted":
        return ["author"]
    if pub.type == "abstract" and pub.status == "published":
        return ["abstract", "poster"] if pub.presentation == "poster" else ["abstract"]
    if pub.type == "thesis" and pub.status == "published":
        return ["author"]
    return []


def present_variants(folder: Path) -> set[str]:
    if not folder.is_dir():
        return set()
    return {v for p in folder.iterdir() if p.is_file() and (v := variant_of(p.name))}


@dataclass
class MissingRow:
    id: str
    type: str
    year: int | None
    title: str
    missing: list[str]  # files to add
    link: str | None
    warnings: list[str] = field(default_factory=list)  # files you may not be able to find
    notes: list[str] = field(default_factory=list)  # why, and where to get each


def needs(pub: Publication, have: set[str], today: dt.date | None = None
          ) -> tuple[list[str], list[str], list[str]]:
    """(missing, warnings, notes) for one record: its archive copies plus what the website's
    PDF icon needs (acad.webcopy)."""
    missing = [f"{v}.pdf" for v in expected_variants(pub) if v not in have]
    warnings: list[str] = []
    notes: list[str] = []
    copy = web_pdf(pub, have, today)
    for n in copy.needs if copy else []:
        target = missing if n.level == "missing" else warnings
        if n.file not in target:
            target.append(n.file)
        notes.append(f"{n.file}: {n.why}" + (f" ({n.url})" if n.url else ""))
    return missing, warnings, notes


def missing_files(db: Database, variant: str | None = None, pub_type: str | None = None,
                  today: dt.date | None = None) -> list[MissingRow]:
    """Records lacking expected PDFs, grouped by type and in chronological order."""
    rows = []
    for pub in sorted(db.publications.values(), key=lambda p: (p.type, p.sort_key())):
        if pub_type and pub.type != pub_type:
            continue
        lacking, warnings, notes = needs(pub, present_variants(db.paths.files / pub.id), today)
        if variant:
            lacking = [f for f in lacking if f == f"{variant}.pdf"]
            warnings = [f for f in warnings if f == f"{variant}.pdf"]
            notes = [n for n in notes if n.startswith(f"{variant}.pdf")]
        if lacking or warnings:
            link = f"https://doi.org/{pub.ids.doi}" if pub.ids.doi else pub.links.url
            rows.append(MissingRow(pub.id, pub.type, pub.year, pub.title, lacking, link,
                                   warnings, notes))
    return rows


def write_missing_reports(rows: list[MissingRow], folder: Path) -> list[Path]:
    """build/reports/missing-files.md and .csv."""
    folder.mkdir(parents=True, exist_ok=True)
    md, csv_path = folder / "missing-files.md", folder / "missing-files.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "type", "year", "missing", "warning", "title", "link", "notes"])
        for r in rows:
            w.writerow([r.id, r.type, r.year or "", ";".join(r.missing), ";".join(r.warnings),
                        r.title, r.link or "", " | ".join(r.notes)])
    n_missing = sum(len(r.missing) for r in rows)
    n_warn = sum(len(r.warnings) for r in rows)
    lines = ["# Missing PDFs", "",
             f"{n_missing} files missing and {n_warn} warnings in {len(rows)} records. Save each "
             "file as `files/<ID>/<name>.pdf`. *Missing*: add it. *Warning*: add it if you can "
             "find it (the website falls back to another copy or shows no PDF icon).", ""]
    for ptype in dict.fromkeys(r.type for r in rows):
        group = [r for r in rows if r.type == ptype]
        lines += [f"## {ptype.replace('_', ' ')} ({len(group)})", "",
                  "| ID | Year | Missing | Warning | Title | Link | Notes |",
                  "|---|---|---|---|---|---|---|"]
        for r in group:
            title = r.title.replace("|", "\\|")
            link = f"[link]({r.link})" if r.link else ""
            notes = "<br>".join(n.replace("|", "\\|") for n in r.notes)
            lines.append(f"| `{r.id}` | {r.year or ''} | {', '.join(r.missing)} | "
                         f"{', '.join(r.warnings)} | {title} | {link} | {notes} |")
        lines.append("")
    md.write_text("\n".join(lines), encoding="utf-8")
    return [md, csv_path]
