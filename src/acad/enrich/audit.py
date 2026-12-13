"""`acad audit`: compare every record that has a DOI with Crossref, field by field, and list
each difference for you to check by hand. Read-only: it never writes a record.

  authors   surname spelling, first name / first initial, order, missing or extra people
  title     wording (case ignored); differences only in hyphens or quotes listed separately
  venue     journal name, or proceedings and event name (meeting numbers like 22nd/23rd count)
  numbers   volume, issue, pages, article number
  dates     year of publication

Middle initials and spaces inside surnames (MacDonald / Mac Donald) are not reported: Crossref
often drops them.
"""

from __future__ import annotations

import difflib
import html
import re
from dataclasses import dataclass
from pathlib import Path

from unidecode import unidecode

from acad.db import Database
from acad.enrich.enrich import _pages
from acad.enrich.http import Http
from acad.enrich.sources import Found, crossref
from acad.models.publication import Publication
from acad.people import People
from acad.titles import plain_punctuation

KINDS = ("authors", "title", "venue", "numbers", "dates", "punctuation")


@dataclass
class Diff:
    id: str
    kind: str
    field: str
    ours: str
    crossref: str


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unidecode(text).lower())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", unidecode(plain_punctuation(text)).lower())


def _given_tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[\s.\-]+", unidecode(text).lower()) if t]


def _first_names_differ(ours: str, theirs: str) -> bool:
    """'Paul' vs 'M. Paul' agree (a spelled-out name in common); 'Katharine' vs 'Katherine'
    and 'J.' vs 'K.' differ. Middle initials are ignored."""
    a, b = _given_tokens(ours), _given_tokens(theirs)
    if not a or not b:
        return False
    full_a, full_b = {t for t in a if len(t) > 1}, {t for t in b if len(t) > 1}
    if full_a and full_b:
        return not (full_a & full_b)
    return not ({t[0] for t in a} & {t[0] for t in b})


def _surnames_alike(a: str, b: str) -> bool:
    """Same person, different spelling: close letters, or the same parts in another order
    (Martinez-Gonzalez / Gonzalez-Martinez), or one part of a double name
    (Garcia / Garcia-Lopez)."""
    pa = sorted(_letters(x) for x in re.split(r"[\s\-]+", unidecode(a)) if x)
    pb = sorted(_letters(x) for x in re.split(r"[\s\-]+", unidecode(b)) if x)
    if pa == pb or set(pa) <= set(pb) or set(pb) <= set(pa):
        return True
    return difflib.SequenceMatcher(None, _letters(a), _letters(b)).ratio() >= 0.8


def authors(pub: Publication, found: Found, people: People | None = None) -> list[Diff]:
    """Our authors against Crossref's. With `people`, both sides are read as people.yaml
    spells them, so a name we corrected on purpose (Crossref's 'Smith, Ken' for our
    'Smith, Kenneth N.') is not a difference."""
    out: list[Diff] = []
    ours = [a.name for a in pub.authors]
    theirs = [", ".join(x for x in (plain_punctuation(f), plain_punctuation(g)) if x)
              for f, g in found.authors]
    if people is not None:
        theirs = [people.canonical(n) if "," in n else n for n in theirs]
    if not theirs:
        return out

    def add(field: str, a: str, b: str) -> None:
        out.append(Diff(pub.id, "authors", field, a, b))

    def surname(name: str) -> str:
        return name.split(",")[0]

    def given(name: str) -> str:
        return name.split(",", 1)[1] if "," in name else ""

    def check_given(i: int, j: int) -> None:
        if _first_names_differ(given(ours[i]), given(theirs[j])):
            add(f"author {i + 1} first name", ours[i], theirs[j])

    sm = difflib.SequenceMatcher(None, [_letters(surname(n)) for n in ours],
                                 [_letters(surname(n)) for n in theirs], autojunk=False)
    left: list[int] = []  # ours, unmatched
    right: list[int] = []  # Crossref's, unmatched
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2), strict=True):
                check_given(i, j)
        else:
            left += range(i1, i2)
            right += range(j1, j2)
    # the same surname elsewhere: moved; a similar surname: misspelt (and maybe moved)
    for exact in (True, False):
        for i in list(left):
            for j in right:
                a, b = surname(ours[i]), surname(theirs[j])
                if (_letters(a) == _letters(b)) if exact else _surnames_alike(a, b):
                    where = "" if i == j else f" (position {i + 1} here, {j + 1} in Crossref)"
                    if exact:
                        add(f"author {i + 1} order{where}", ours[i], theirs[j])
                        check_given(i, j)
                    else:
                        add(f"author {i + 1} surname{where}", ours[i], theirs[j])
                    left.remove(i)
                    right.remove(j)
                    break
    for i in left:
        add(f"author {i + 1}", ours[i], "(not in Crossref)")
    for j in right:
        add(f"Crossref author {j + 1}", "(not here)", theirs[j])
    return out


_DROP = {"ieee", "proc", "proceedings", "of", "the", "spie", "and", "on", "in"}


def _venue_words(name: str) -> set[str]:
    """Words of a journal or meeting name, without years, the acronym in parentheses and
    filler like 'Proceedings of the' or 'IEEE'; meeting numbers (22nd) are kept."""
    name = re.sub(r"\([A-Z][A-Za-z0-9'\- ]*\)", " ", html.unescape(name)).replace("&", " and ")
    return {w for w in _words(name) if w not in _DROP and not re.fullmatch(r"(19|20)\d\d", w)}


def _venue_differs(ours: str, theirs: str) -> bool:
    """Different unless one name's words contain the other's ('Neuromodulation' is the short
    form of 'Neuromodulation: Technology at the Neural Interface')."""
    a, b = _venue_words(ours), _venue_words(theirs)
    return bool(a and b) and not (a <= b or b <= a)


def compare(pub: Publication, found: Found, people: People | None = None) -> list[Diff]:
    out = authors(pub, found, people)

    def add(kind: str, field: str, a: object, b: object) -> None:
        out.append(Diff(pub.id, kind, field, str(a), str(b)))

    if found.title:
        # meeting abstracts: Crossref appends the abstract number, "(P10-4.007)"
        title = re.sub(r"\s*\([A-Z]*\d[\w.\-]*\)$", "", found.title)
        w1, w2 = _words(pub.title), _words(title)
        if w1 != w2:
            if "".join(w1) == "".join(w2):
                add("punctuation", "title", pub.title, found.title)
            else:
                add("title", "title", pub.title, found.title)

    if pub.type == "journal_article" and pub.journal and found.container:
        if _venue_differs(pub.journal.name, found.container):
            add("venue", "journal", pub.journal.name, found.container)
    if pub.type == "conference_paper":
        series = found.container and re.match(r"lecture notes|advances in", found.container, re.I)
        if pub.proceedings and found.container and not series:
            if _venue_differs(pub.proceedings.name, found.container):
                add("venue", "proceedings", pub.proceedings.name, found.container)
        if pub.event and found.event_name:
            if _venue_differs(pub.event.name, found.event_name):
                add("venue", "event", pub.event.name, found.event_name)
    if pub.type == "preprint" and pub.server and found.server:
        if _letters(pub.server.name) != _letters(found.server):
            add("venue", "server", pub.server.name, found.server)

    for name in ("volume", "issue"):
        a, b = getattr(pub, name), getattr(found, name)
        if a and b and _letters(a) != _letters(b):
            add("numbers", name, a, b)
    if pub.pages and found.pages and _pages(pub.pages) != _pages(found.pages):
        add("numbers", "pages", pub.pages, found.pages)
    if pub.article_number and found.article_number and \
            _letters(pub.article_number) != _letters(found.article_number):
        add("numbers", "article_number", pub.article_number, found.article_number)

    mine = pub.date.published or pub.date.online
    years = {d.year for d in (found.published, found.online) if d}
    if mine and years and mine.year not in years:
        add("dates", "year", mine.year, " / ".join(str(y) for y in sorted(years)))
    return out


@dataclass
class Variant:
    a: str
    a_ids: list[str]
    b: str
    b_ids: list[str]


def variants(db: Database) -> list[Variant]:
    """The same person spelt two ways across all records (abstracts included, no service
    needed): a similar surname with the same first name, or the same surname with a first name
    that differs by a letter or two. Middle initials ('Brian' / 'Brian L.') are not reported;
    your own name variants are known spellings, and two names that are both entries in
    people.yaml were told apart on purpose."""
    where: dict[str, list[str]] = {}
    for pub in sorted(db.publications.values(), key=lambda p: p.id):
        for a in pub.authors:
            if not a.group and "," in a.name:
                where.setdefault(a.name, []).append(pub.id)
    known = [set(db.profile.name_variants)] if db.profile else []
    entries = {p.name for p in db.people.persons}
    names = sorted(where)
    parsed = {n: (_letters(n.split(",")[0]), _given_tokens(n.split(",", 1)[1])) for n in names}
    out = []
    for i, x in enumerate(names):
        sx, gx = parsed[x]
        for y in names[i + 1:]:
            sy, gy = parsed[y]
            if not gx or not gy or gx[0][0] != gy[0][0] or any({x, y} <= k for k in known) \
                    or {x, y} <= entries:
                continue
            fx, fy = gx[0], gy[0]
            if sx == sy:
                alike = len(fx) > 2 and len(fy) > 2 and fx != fy and \
                    difflib.SequenceMatcher(None, fx, fy).ratio() >= 0.8
            else:
                close = difflib.SequenceMatcher(None, sx, sy)
                alike = close.quick_ratio() >= 0.85 and close.ratio() >= 0.85 and \
                    not _first_names_differ(x.split(",", 1)[1], y.split(",", 1)[1])
            if alike:
                out.append(Variant(x, where[x], y, where[y]))
    return out


def audit(db: Database, http: Http, progress=None) -> tuple[list[Diff], list[str]]:
    """All differences, and the IDs whose DOI Crossref doesn't know (arXiv: DataCite)."""
    pubs = [p for p in sorted(db.publications.values(), key=lambda p: p.id) if p.ids.doi]
    diffs: list[Diff] = []
    unknown: list[str] = []
    for n, pub in enumerate(pubs, 1):
        if progress:
            progress(n, len(pubs), pub.id)
        found = crossref(http, pub.ids.doi)
        if found is None:
            unknown.append(pub.id)
            continue
        diffs += compare(pub, found, db.people)
    return diffs, unknown


def report(diffs: list[Diff], unknown: list[str], checked: int, path: Path,
           spelled: list[Variant] | None = None) -> Path:
    titles = {"authors": "Authors", "title": "Titles", "venue": "Journal, proceedings, event",
              "numbers": "Volume, issue, pages", "dates": "Years",
              "punctuation": "Titles: hyphens and quotes only (usually fine)"}
    lines = ["# Crossref audit\n",
             f"{checked} records with a DOI compared with Crossref; {len(diffs)} differences. "
             "Crossref is usually right about spelling, but not always (it can lack accents, "
             "or list a consortium as a person). Fix the record by hand where Crossref is "
             "right; nothing here is written automatically.\n"]
    for kind in KINDS:
        part = [d for d in diffs if d.kind == kind]
        if not part:
            continue
        lines += [f"\n## {titles[kind]} ({len(part)})\n", "| ID | Field | Here | Crossref |",
                  "|---|---|---|---|"]
        lines += [f"| {d.id} | {d.field} | {d.ours.replace('|', '/')} | "
                  f"{d.crossref.replace('|', '/')} |" for d in part]
    if spelled:
        lines += [f"\n## Spelt two ways across your records ({len(spelled)})\n",
                  "All records, abstracts included. Usually one spelling is a typo; sometimes "
                  "they are two different people.\n",
                  "| Spelling | Used in | Other spelling | Used in |", "|---|---|---|---|"]
        lines += [f"| {v.a} | {', '.join(v.a_ids)} | {v.b} | {', '.join(v.b_ids)} |"
                  for v in spelled]
    if unknown:
        lines += ["\n## Not in Crossref\n", "Registered elsewhere (arXiv uses DataCite); not "
                  "compared.\n"] + [f"- {u}" for u in unknown]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
