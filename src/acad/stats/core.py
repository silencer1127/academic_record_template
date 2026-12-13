"""The pieces every statistic shares: report registry, career stages, your authorship role, and
the mentee counts the CV also uses.

A report is a function `(Context) -> Section` registered with `@report`; adding a statistic means
adding one function in acad.stats.reports. Writers (acad.stats.writers) turn sections into
markdown and a self-contained HTML page.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from acad.db import Database
from acad.models.publication import Publication
from acad.models.sections import Mentee
from acad.stats.metrics import Snapshot

PUBLIC = {"accepted", "in_press", "published"}
UNDER_REVIEW = {"submitted", "revision"}
PAPER_TYPES = ("journal_article", "conference_paper")
Role = Literal["first", "middle", "senior"]


# ---------------------------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------------------------

@dataclass
class Table:
    columns: list[str]
    rows: list[list[str | int | float | None]]
    title: str | None = None
    note: str | None = None
    numeric: set[int] = field(default_factory=set)  # columns to right-align, sort as numbers


@dataclass
class Chart:
    """A bar chart: one bar group per label; several series are stacked."""
    title: str
    labels: list[str]
    series: dict[str, list[float]]  # series name -> one value per label
    note: str | None = None


@dataclass
class Section:
    key: str
    title: str
    intro: str = ""
    tables: list[Table] = field(default_factory=list)
    charts: list[Chart] = field(default_factory=list)


@dataclass
class Context:
    db: Database
    today: dt.date
    snapshots: list[Snapshot]  # oldest first

    @property
    def latest(self) -> Snapshot | None:
        return self.snapshots[-1] if self.snapshots else None

    @property
    def previous(self) -> Snapshot | None:
        return self.snapshots[-2] if len(self.snapshots) > 1 else None


Report = Callable[[Context], Section]
REPORTS: list[Report] = []


def report(fn: Report) -> Report:
    REPORTS.append(fn)
    return fn


def run_all(ctx: Context) -> list[Section]:
    import acad.stats.reports  # noqa: F401  (registers the reports)

    return [fn(ctx) for fn in REPORTS]


# ---------------------------------------------------------------------------------------------
# career stages
# ---------------------------------------------------------------------------------------------

@dataclass
class Stage:
    label: str
    start: dt.date | None  # None: from the beginning
    end: dt.date | None  # last day; None: ongoing

    def span(self) -> str:
        a = self.start.strftime("%Y-%m") if self.start else "…"
        b = self.end.strftime("%Y-%m") if self.end else "now"
        return f"{a}\u00a0–\u00a0{b}"  # no line break inside a period

    def contains(self, day: dt.date) -> bool:
        return (self.start is None or day >= self.start) and (self.end is None or day <= self.end)


def career_stages(db: Database) -> list[Stage]:
    """From education.yaml, training.yaml and appointments.yaml (faculty): one stage per degree
    (consecutive degrees at one institution merge into the last, e.g. two M.S. on the way to a
    Ph.D.), one per training position, one per faculty appointment. Each stage runs until the
    next one starts."""
    marks: list[tuple[dt.date | None, str]] = []
    groups: list[list] = []
    for e in sorted(db.section("education.yaml"), key=lambda e: e.end.key):
        if groups and groups[-1][-1].institution == e.institution:
            groups[-1].append(e)
        else:
            groups.append([e])
    prev_end: dt.date | None = None
    for g in groups:
        last = g[-1]
        start = prev_end + dt.timedelta(days=1) if prev_end else None
        marks.append((start, f"{last.degree or 'Student'} student, {last.institution}"))
        prev_end = last.end.last_day()
    for t in db.section("training.yaml"):
        if t.first_start:
            marks.append((t.first_start.first_day(), f"{t.title}, {t.institution}"))
    for a in db.section("appointments.yaml"):
        if a.kind == "faculty" and a.first_start:
            marks.append((a.first_start.first_day(), f"{a.title}, {a.institution}"))
    marks.sort(key=lambda m: m[0] or dt.date.min)
    stages = []
    for i, (start, label) in enumerate(marks):
        nxt = marks[i + 1][0] if i + 1 < len(marks) else None
        stages.append(Stage(label, start, nxt - dt.timedelta(days=1) if nxt else None))
    return stages


def work_date(pub: Publication, today: dt.date) -> dt.date:
    """When a work counts: abstracts at the meeting, papers when they first appeared, manuscripts
    when submitted (else today)."""
    if pub.is_manuscript:
        d = pub.date.submitted
    elif pub.type == "abstract":
        d = (pub.event.start if pub.event else None) or pub.date.published
    else:
        d = pub.date.online or pub.date.published or pub.date.accepted or pub.date.submitted
    return d.first_day() if d else today


def stage_of(stages: list[Stage], day: dt.date) -> Stage | None:
    return next((s for s in stages if s.contains(day)), None)


# ---------------------------------------------------------------------------------------------
# authorship
# ---------------------------------------------------------------------------------------------

def my_role(db: Database, pub: Publication) -> Role | None:
    """first: first or co-first author (a sole author counts as first); senior: last or
    co-senior; middle: anything else. None if you are not an author."""
    n = len(pub.authors)
    for i, a in enumerate(pub.authors):
        if db.is_me(a):
            if i == 0 or a.equal == "first":
                return "first"
            if i == n - 1 or a.equal == "senior":
                return "senior"
            return "middle"
    return None


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    test: Callable[[Database, Publication], bool]


KINDS = [
    Kind("journal", "Journal articles",
         lambda db, p: p.type == "journal_article" and p.status in PUBLIC),
    Kind("conference", "Conference papers",
         lambda db, p: p.type == "conference_paper" and p.status in PUBLIC),
    Kind("preprint", "Preprints (paper not out yet)",
         lambda db, p: p.type == "preprint" and p.status == "posted" and not db.is_followed(p)),
    Kind("abstract", "Abstracts", lambda db, p: p.type == "abstract" and p.status == "published"),
    Kind("review", "Manuscripts under review",
         lambda db, p: p.type in PAPER_TYPES and p.status in UNDER_REVIEW),
]


# ---------------------------------------------------------------------------------------------
# mentees (the CV's mentee section uses these counts too)
# ---------------------------------------------------------------------------------------------

@dataclass
class MenteeOutput:
    papers: int = 0  # journal/conference papers accepted, in press or published
    first_author: int = 0  # of those, with the mentee as first or co-first author
    abstracts: int = 0
    preprints: int = 0  # posted, paper not out yet
    submitted: int = 0  # papers under review
    in_prep: int = 0
    ids: list[str] = field(default_factory=list)


def mentee_output(db: Database, mentee: Mentee) -> MenteeOutput:
    """Counted from the publications where an author flagged `mentee: true` is this mentee."""
    out = MenteeOutput()
    for p in sorted(db.publications.values(), key=lambda p: p.sort_key()):
        idx = [i for i, a in enumerate(p.authors) if a.mentee and db.mentee_for(a) is mentee]
        if not idx:
            continue
        out.ids.append(p.id)
        if p.type in PAPER_TYPES:
            if p.status in PUBLIC:
                out.papers += 1
                a = p.authors[idx[0]]
                out.first_author += idx[0] == 0 or a.equal == "first"
            out.submitted += p.status in UNDER_REVIEW
            out.in_prep += p.status == "in_preparation"
        elif p.type == "abstract" and p.status == "published":
            out.abstracts += 1
        elif p.type == "preprint" and p.status == "posted" and not db.is_followed(p):
            out.preprints += 1
    return out


# ---------------------------------------------------------------------------------------------
# citations: one unit per work (a preprint's citations count with its paper)
# ---------------------------------------------------------------------------------------------

@dataclass
class CitedWork:
    id: str
    cited_by: int
    by_year: dict[int, int]
    merged: list[str] = field(default_factory=list)  # preprints whose counts were added


def cited_works(db: Database, snap: Snapshot) -> list[CitedWork]:
    """Published papers and unpublished preprints with their citations. A preprint followed by
    a paper adds its citations to the paper's, unless OpenAlex already treats both as one work
    (same OpenAlex ID). Abstracts are left out."""
    units: dict[str, CitedWork] = {}
    for p in db.publications.values():
        w = snap.works.get(p.id)
        if w is None:
            continue
        if (p.type in PAPER_TYPES and p.status in PUBLIC) or \
                (p.type == "preprint" and p.status == "posted" and not db.is_followed(p)):
            units[p.id] = CitedWork(p.id, w.cited_by, dict(w.by_year))
    for p in db.publications.values():
        w = snap.works.get(p.id)
        if w is None or p.type != "preprint" or not db.is_followed(p):
            continue
        target = next((f for f in p.followed_by if f in units), None)
        if target is None:
            continue
        tw = snap.works.get(target)
        if tw and tw.openalex and tw.openalex == w.openalex:
            continue  # OpenAlex merged them already
        u = units[target]
        u.cited_by += w.cited_by
        for y, n in w.by_year.items():
            u.by_year[y] = u.by_year.get(y, 0) + n
        u.merged.append(p.id)
    return sorted(units.values(), key=lambda u: (-u.cited_by, u.id))


def h_index(counts: list[int]) -> int:
    ranked = sorted(counts, reverse=True)
    return sum(1 for i, c in enumerate(ranked, 1) if c >= i)


def i10_index(counts: list[int]) -> int:
    return sum(1 for c in counts if c >= 10)
