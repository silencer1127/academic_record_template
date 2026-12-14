"""`acad enrich`: fill empty fields from Crossref and NCBI, never overwrite.

Each record gets a list of proposed `Change`s:
  fill      the field is empty here and the service has a value  -> written with --write
  refine    a year-only date becomes year-month(-day), same year   -> written with --write
  conflict  both have a value and they differ                       -> reported only
  check     title (compared ignoring case and punctuation) or author count differs -> reported
  take      Crossref's title/authors, only when asked with --take for named records

Crossref titles are shown and taken in sentence case with known acronyms (acad.titles).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from unidecode import unidecode

from acad import yamlio
from acad.db import Database
from acad.enrich.http import Http
from acad.enrich.sources import Found, crossref, pubmed_ids
from acad.models.common import PartialDate
from acad.models.publication import Publication
from acad.people import People
from acad.titles import known_terms, plain_punctuation, sentence_case

ENRICHED_TYPES = ("journal_article", "conference_paper", "preprint")
WRITABLE = ("fill", "refine", "take")
TAKEABLE = ("title", "authors")


@dataclass
class Change:
    id: str
    path: tuple[str, ...]  # e.g. ("date", "online")
    old: Any
    new: Any
    kind: Literal["fill", "refine", "conflict", "check", "take"]
    note: str = ""

    @property
    def field(self) -> str:
        return ".".join(self.path)


def _norm(text: str | None) -> str:
    """Comparison key: ASCII, lower case, letters and digits only ('Raguž' == 'Raguz̆')."""
    return re.sub(r"[^a-z0-9]", "", unidecode(text or "").lower())


def _pages(text: str | None) -> tuple[str, str] | None:
    """'1549-58' and '1549–1558' both -> ('1549', '1558')."""
    if not text:
        return None
    parts = re.split(r"\s*[-–—]+\s*", text.strip())
    if len(parts) != 2:
        return (text.strip(), "")
    a, b = parts
    if a.isdigit() and b.isdigit() and len(b) < len(a):
        b = a[: len(a) - len(b)] + b
    return (a, b)


def crossref_authors(pub: Publication, found: Found,
                     people: People | None = None) -> list[dict[str, Any]]:
    """Crossref's author list as our author dicts. Authors already here (same surname) keep
    their full name and flags; the order is Crossref's. New authors are written as
    people.yaml spells them when the file knows them (`fix`, accents/punctuation)."""
    ours = {}
    for a in pub.authors:
        ours.setdefault(_norm(a.name.split(",")[0]), a)
    out = []
    for family, given in found.authors:
        a = ours.pop(_norm(family), None)
        if a is not None:
            out.append(a.model_dump(exclude_defaults=True))
        elif given:
            name = f"{family}, {given}"
            m = people.match(name) if people is not None else None
            out.append({"name": m.correction if m is not None and m.correction else name})
        else:
            out.append({"name": family, "group": True})
    return out


def propose(pub: Publication, found: Found | None, pmids: dict[str, tuple],
            take: tuple[str, ...] = (), terms: dict[str, str] | None = None,
            people: People | None = None) -> list[Change]:
    out: list[Change] = []
    title = plain_punctuation(sentence_case(found.title, terms)) \
        if found is not None and found.title else None

    def add(path: tuple[str, ...], old: Any, new: Any, kind: str, note: str = "") -> None:
        out.append(Change(pub.id, path, old, new, kind, note))  # type: ignore[arg-type]

    def simple(path: tuple[str, ...], old: Any, new: Any) -> None:
        if new in (None, ""):
            return
        if old in (None, ""):
            add(path, old, new, "fill")
        elif str(old).strip().lower() != str(new).strip().lower():
            add(path, old, new, "conflict")

    if "title" in take and title and title != pub.title:
        add(("title",), pub.title, title, "take")
    if found is not None and "authors" in take and found.authors:
        new = crossref_authors(pub, found, people)
        if new != [a.model_dump(exclude_defaults=True) for a in pub.authors]:
            add(("authors",), len(pub.authors), new, "take",
                f"{len(pub.authors)} -> {len(new)} authors from Crossref")
    if found is not None:
        if "title" not in take and _norm(title) and _norm(title) != _norm(pub.title):
            add(("title",), pub.title, title, "check", "title differs")
        if "authors" not in take and found.authors and len(found.authors) != len(pub.authors):
            ours = {_norm(a.name.split(",")[0]) for a in pub.authors}
            theirs = {_norm(f) for f, _ in found.authors}
            missing = sorted(f for f, _ in found.authors if _norm(f) not in ours)
            extra = sorted(a.name.split(",")[0] for a in pub.authors
                           if _norm(a.name.split(",")[0]) not in theirs)
            detail = "; ".join(x for x in (
                f"only in Crossref: {', '.join(missing)}" if missing else "",
                f"only here: {', '.join(extra)}" if extra else "") if x)
            add(("authors",), len(pub.authors), len(found.authors), "check",
                "number of authors differs" + (f" ({detail})" if detail else ""))
        simple(("volume",), pub.volume, found.volume)
        simple(("issue",), pub.issue, found.issue)
        if pub.pages or pub.article_number:
            if pub.pages and found.pages and _pages(pub.pages) != _pages(found.pages):
                add(("pages",), pub.pages, found.pages, "conflict")
            if pub.article_number and found.article_number and \
                    pub.article_number.lower() != found.article_number.lower():
                add(("article_number",), pub.article_number, found.article_number, "conflict")
        elif found.pages:
            add(("pages",), None, found.pages, "fill")
        elif found.article_number:
            add(("article_number",), None, found.article_number, "fill")
        if pub.type != "preprint" and not pub.publisher and found.publisher:
            add(("publisher",), None, found.publisher, "fill")  # spelling varies: fill only
        if pub.type == "journal_article" and pub.journal and not pub.journal.abbrev:
            simple(("journal", "abbrev"), None, found.container_short)

        mine, theirs = pub.date.published, found.published
        if theirs is not None:
            if mine is None:
                add(("date", "published"), None, theirs, "fill")
            elif pub.type == "conference_paper" and mine.year == theirs.year:
                pass  # meeting month vs. proceedings month: the record's meeting date wins
            elif theirs.month is None and mine.year == theirs.year:
                pass  # the service is less precise
            elif mine.year != theirs.year:
                add(("date", "published"), mine, theirs, "conflict",
                    "year differs (print vs. online?)")
            elif mine.key != theirs.key:
                more_precise = (mine.month is None and theirs.month) or \
                               (mine.month == theirs.month and mine.day is None and theirs.day)
                if more_precise:
                    add(("date", "published"), mine, theirs, "refine")
                else:
                    add(("date", "published"), mine, theirs, "conflict")
        if found.online is not None and pub.date.online is None:
            add(("date", "online"), None, found.online, "fill")
        if pub.type == "conference_paper" and pub.event and found.event_start \
                and pub.event.start is None:
            add(("event", "start"), None, found.event_start, "fill")

    pmid, pmcid = pmids.get((pub.ids.doi or "").lower(), (None, None))
    simple(("ids", "pmid"), pub.ids.pmid, pmid)
    simple(("ids", "pmcid"), pub.ids.pmcid, pmcid)
    return out


def gather(db: Database, http: Http, ids: list[str] | None = None,
           progress=None, take: tuple[str, ...] = ()) -> list[Change]:
    """Look up every eligible record (or just `ids`) and return all proposed changes."""
    pubs = [p for p in sorted(db.publications.values(), key=lambda p: p.id)
            if p.ids.doi and p.type in ENRICHED_TYPES and (not ids or p.id in ids)]
    pmids = pubmed_ids(http, [p.ids.doi.lower() for p in pubs if p.type != "preprint"])
    terms = known_terms(p.title for p in db.publications.values())
    changes: list[Change] = []
    for i, pub in enumerate(pubs, 1):
        if progress:
            progress(i, len(pubs), pub.id)
        changes += propose(pub, crossref(http, pub.ids.doi), pmids, take, terms, db.people)
    return changes


# ---------------------------------------------------------------------------------------------
# Writing back (round-trip YAML: comments, order and flow style are kept)
# ---------------------------------------------------------------------------------------------

FIELD_ORDER = list(Publication.model_fields)
NUMBERISH = {"volume", "issue", "pages", "article_number", "pmid"}


def yaml_value(key: str, value: Any) -> Any:
    """Our YAML conventions: dates as 2018 / '2018-01' / 2018-01-15, plain numbers as ints."""
    if isinstance(value, PartialDate):
        if value.month is None:
            return value.year
        if value.day is None:
            return f"{value.year}-{value.month:02d}"
        return dt.date(value.year, value.month, value.day)
    if key in NUMBERISH and isinstance(value, str) and re.fullmatch(r"[1-9]\d{0,8}", value):
        return int(value)
    return value


def _insert(node: CommentedMap, key: str, value: Any, order: list[str] | None) -> None:
    if key in node or order is None or key not in order:
        node[key] = value
        return
    later = order[order.index(key) + 1:]
    for pos, existing in enumerate(node):
        if existing in later:
            node.insert(pos, key, value)
            return
    node[key] = value


def apply(db: Database, changes: list[Change]) -> list[Path]:
    """Write fill/refine changes into the YAML files; returns the files changed."""
    written = []
    by_id: dict[str, list[Change]] = {}
    for c in changes:
        if c.kind in WRITABLE:
            by_id.setdefault(c.id, []).append(c)
    for rid, items in sorted(by_id.items()):
        path = db.sources[rid]
        data = yamlio.load(path)
        for c in items:
            node = data
            for depth, key in enumerate(c.path[:-1]):
                if key not in node:
                    child = CommentedMap()
                    child.fa.set_flow_style()
                    _insert(node, key, child, FIELD_ORDER if depth == 0 else None)
                node = node[key]
            leaf = c.path[-1]
            if c.path == ("authors",):
                node["authors"] = _author_nodes(c.new)
                continue
            if c.kind == "take":
                node[leaf] = c.new
                continue
            _insert(node, leaf, yaml_value(leaf, c.new), FIELD_ORDER if len(c.path) == 1 else None)
        Publication.model_validate(_plain(data))  # never write a record that would not load
        yamlio.dump(data, path)
        written.append(path)
    return written


def _author_nodes(authors: list[dict[str, Any]]) -> CommentedSeq:
    """Authors as blocks ("- name: Last, Given" then its flags), as `acad add doi` writes them."""
    seq = CommentedSeq()
    for a in authors:
        seq.append(CommentedMap(a))
    return seq


def _plain(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_plain(v) for v in node]
    if isinstance(node, dt.date):
        return node.isoformat()
    return node


def report(changes: list[Change], path: Path, written: bool) -> Path:
    def show(v: Any) -> str:
        return "∅" if v in (None, "") else (v.iso() if isinstance(v, PartialDate) else str(v))

    counts = {k: sum(c.kind == k for c in changes) for k in ("fill", "refine", "conflict",
                                                             "check", "take")}
    out = ["# acad enrich\n",
           f"{counts['fill']} fills and {counts['refine']} refinements "
           f"({'written' if written else 'not written; run with --write'}), "
           f"{counts['take']} taken from Crossref, "
           f"{counts['conflict']} conflicts and {counts['check']} checks (reported only: "
           "fix by hand, or adopt Crossref's version with `acad enrich --take title|authors "
           "ID ...`).\n"]
    for kind, title in [("take", "Taken from Crossref"), ("conflict", "Conflicts"),
                        ("check", "Checks"),
                        ("fill", "Fills"), ("refine", "Refinements")]:
        items = [c for c in changes if c.kind == kind]
        if not items:
            continue
        out.append(f"\n## {title} ({len(items)})\n")
        for c in sorted(items, key=lambda c: (c.id, c.field)):
            note = f" — {c.note}" if c.note else ""
            new = f"{len(c.new)} authors" if c.path == ("authors",) and c.kind == "take" \
                else show(c.new)
            out.append(f"- `{c.id}` {c.field}: `{show(c.old)}` → `{new}`{note}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
