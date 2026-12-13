"""Harvard CV data: every section filtered, ordered, and formatted here, written
as JSON that cv/harvard/main.typ lays out. Cells are Typst markup (already escaped).

JSON shape: {"meta": {...}, "numbers": {...}, "facts": {...}, "sections": [section, ...]}
  section = {"key", "title", "blocks": [block, ...], "extra": path | null}
  block   = {"type": "heading", "level": 2|3|4, "text"}
          | {"type": "table", "layout", "rows": [[cell, ...], ...]}
          | {"type": "list", "items": [cell, ...]}
          | {"type": "citations", "items": [{"text", "link", "children": [...]}]}
          | {"type": "text", "text", "size": "small" | null}
Sections and headings without content are dropped, so the template never shows empty ones.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from acad import yamlio
from acad.cite import Citation, Style, cite
from acad.db import Database
from acad.facts import fill, show
from acad.models.common import Dated, Model, PartialDate
from acad.models.publication import Publication
from acad.models.sections import Grant, Mentee
from acad.models.talk import Talk
from acad.writers import typst, typst_escape

BR = " \\ "  # Typst line break inside a cell
DASH = "\u2009\u2013\u2009"  # date ranges: thin space, en dash, thin space (as the old CV)

SECTION_KEYS = [
    "education", "training", "faculty_appointments", "hospital_appointments",
    "harvard_programs", "other_positions", "leadership", "committees", "societies",
    "grant_reviews", "editorial", "honors", "funding", "local_teaching", "outside_teaching",
    "clinical", "teaching_innovations", "tech_innovations", "community", "scholarship",
    "narrative",
]


class HarvardConfig(Model):
    """cv/harvard/config.yaml"""

    sections: dict[str, bool] = Field(default_factory=dict)  # key -> show (default true)
    abstract_window_years: int | None = 3  # abstracts from (build year - N) on; null = all
    preprint_window_years: int | None = None  # null = no window
    journal_names: Literal["full", "abbrev"] = "full"

    def shows(self, key: str) -> bool:
        return self.sections.get(key, True)


def load_config(path: Path) -> HarvardConfig:
    return HarvardConfig.model_validate(yamlio.load(path) or {}) if path.exists() \
        else HarvardConfig()


# ---------------------------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------------------------


def e(text: str | None) -> str:
    return typst_escape(text or "")


def lines(*parts: str | None) -> str:
    """Join non-empty (already escaped) parts with line breaks."""
    return BR.join(p for p in parts if p)


def mmyy(d: PartialDate | None) -> str:
    """MM/YY when the month is known, else the year."""
    if d is None:
        return ""
    return f"{d.month:02d}/{d.year % 100:02d}" if d.month else str(d.year)


def year(d: PartialDate | None) -> str:
    return str(d.year) if d else ""


def span(start: PartialDate | None, end: PartialDate | None,
         fmt: Callable[[PartialDate | None], str] = mmyy) -> str:
    """'06/19 – 10/20', '07/26 –' (ongoing), or a single date when start == end
    (thin spaces around the dash)."""
    if start is None:
        return fmt(end)
    if end is not None and fmt(end) == fmt(start):
        return fmt(start)
    return f"{fmt(start)}{DASH}{fmt(end)}" if end else f"{fmt(start)}{DASH.rstrip()}"


def comma_break(text: str) -> list[str]:
    """'The Graduate School, University of X' -> ['The Graduate School,', 'University of X']."""
    head, sep, tail = text.partition(", ")
    return [head + ",", tail] if sep else [text]


def periods(entry: Dated, fmt: Callable[[PartialDate | None], str] = mmyy) -> str:
    return BR.join(span(p.start, p.end, fmt) for p in entry.all_periods())


NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
                "ten", "eleven", "twelve"]


def count(n: int, singular: str, plural: str | None = None) -> str:
    word = NUMBER_WORDS[n] if n < len(NUMBER_WORDS) else str(n)
    return f"{word} {singular if n == 1 else (plural or singular + 's')}"


def join_list(items: list[str]) -> str:
    """'a', 'a and b', 'a, b, and c'."""
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


# ---------------------------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------------------------


class Section:
    def __init__(self, key: str, title: str) -> None:
        self.key, self.title = key, title
        self.blocks: list[dict[str, Any]] = []
        self._pending: list[dict[str, Any]] = []  # headings waiting for content

    def heading(self, text: str, level: int = 2) -> None:
        self._pending = [h for h in self._pending if h["level"] < level]
        self._pending.append({"type": "heading", "level": level, "text": e(text)})

    def add(self, block: dict[str, Any]) -> None:
        empty = (block["type"] == "table" and not block["rows"]) or \
                (block["type"] in ("list", "citations") and not block["items"])
        if empty:
            return
        self.blocks += self._pending
        self._pending = []
        self.blocks.append(block)

    def table(self, layout: str, rows: list[list[str]]) -> None:
        self.add({"type": "table", "layout": layout, "rows": rows})

    def to_json(self, extra: str | None) -> dict[str, Any] | None:
        if not self.blocks and not extra:
            return None
        return {"key": self.key, "title": self.title, "blocks": self.blocks, "extra": extra}


def citation_json(c: Citation) -> dict[str, Any]:
    return {"text": typst(c.runs), "link": c.link,
            "children": [citation_json(k) for k in c.children]}


# ---------------------------------------------------------------------------------------------
# The builder
# ---------------------------------------------------------------------------------------------


PUBLIC = {"accepted", "in_press", "published"}
MENTEE_GROUPS = [  # (category, heading), in the CV's order
    ("faculty", "Faculty"),
    ("postdoc", "Postdoctoral Fellows"),
    ("clinical_trainee", "Clinical Fellows"),
    ("harvard_medical_student", "Medical Students"),
    ("harvard_dental_student", "Dental Students"),
    ("harvard_graduate_student", "Harvard Graduate Students"),
    ("graduate_student", "Graduate Students"),
    ("research_staff", "Research Assistants, Research Technologists, and Data Analysts"),
    ("harvard_undergraduate", "Undergraduate Students"),
    ("non_harvard", "Non-Harvard Learners"),
]
SCOPES = [("local", "Local"), ("regional", "Regional"), ("national", "National"),
          ("international", "International")]
TALK_KIND = {
    "invited_talk": "Invited talk", "selected_oral": "Selected oral presentation",
    "keynote": "Keynote", "plenary": "Plenary talk", "grand_rounds": "Grand rounds",
    "lecture": "Lecture", "workshop": "Workshop", "panel": "Panelist", "moderator": "Moderator",
    "visiting_professorship": "Visiting professorship", "seminar": "Seminar", "other": "",
}


class HarvardCV:
    def __init__(self, db: Database, config: HarvardConfig | None = None,
                 today: dt.date | None = None, cv_dir: Path | None = None) -> None:
        self.db = db
        self.config = config or HarvardConfig()
        self.today = today or dt.date.today()
        self.cv_dir = cv_dir
        self.style = Style(journal_names=self.config.journal_names)

    # -- publication selection ---------------------------------------------
    def pubs(self, keep: Callable[[Publication], bool]) -> list[Publication]:
        return sorted((p for p in self.db.publications.values() if keep(p)),
                      key=lambda p: p.sort_key())

    def journal_articles(self) -> list[Publication]:
        return self.pubs(lambda p: p.type == "journal_article" and p.status in PUBLIC
                         and p.genre not in ("letter", "case_report"))

    def conference_papers(self) -> list[Publication]:
        return self.pubs(lambda p: p.type == "conference_paper" and p.status in PUBLIC)

    def by_genre(self, genre: str) -> list[Publication]:
        return self.pubs(lambda p: p.type == "journal_article" and p.status in PUBLIC
                         and p.genre == genre)

    def selected_orals(self) -> set[str]:
        """Abstracts I presented as a selected oral (listed under presentations instead)."""
        return {ref for t in self.db.talks.values() if t.kind == "selected_oral"
                for ref in t.based_on}

    def abstracts(self) -> list[Publication]:
        window = self.config.abstract_window_years
        first_year = self.today.year - window if window is not None else 0
        orals = self.selected_orals()

        def keep(p: Publication) -> bool:
            if p.type != "abstract" or p.status != "published":
                return False
            if p.awards:
                return True  # award-winning abstracts are listed regardless
            return (p.year or 0) >= first_year and not self.db.is_followed(p) \
                and p.id not in orals

        return self.pubs(keep)

    def preprints(self) -> list[Publication]:
        window = self.config.preprint_window_years
        first_year = self.today.year - window if window is not None else 0
        return self.pubs(lambda p: p.type == "preprint" and p.status == "posted"
                         and not self.db.is_followed(p) and (p.year or 0) >= first_year)

    def theses(self) -> list[Publication]:
        return self.pubs(lambda p: p.type == "thesis" and p.status == "published")

    def citations(self, pubs: Iterable[Publication]) -> dict[str, Any]:
        items = [citation_json(cite(p, self.db.is_me, self.style)) for p in pubs]
        return {"type": "citations", "items": items}

    # -- numbers for the narrative ----------------------------------------------------------
    def numbers(self) -> dict[str, int]:
        papers = self.journal_articles() + self.conference_papers()

        def first(p: Publication) -> bool:
            return self.db.is_me(p.authors[0]) or any(
                self.db.is_me(a) and a.equal == "first" for a in p.authors)

        def co_first(p: Publication) -> bool:
            return any(self.db.is_me(a) and a.equal == "first" for a in p.authors)

        return {
            "journal": len(self.journal_articles()),
            "conference": len(self.conference_papers()),
            "first_author": sum(first(p) for p in papers),
            "co_first_author": sum(co_first(p) for p in papers),
            "abstracts": len(self.abstracts()),
            "preprints": len(self.preprints()),
        }

    # -- mentees ---------------------------------------------------------------------------
    def mentee_counts(self, mentee: Mentee) -> str:
        """'Three journal/conference publications, one abstract, and one manuscript
        submitted.' Counted from publications where the mentee is flagged (the same counts as
        the stats report, acad.stats.core.mentee_output)."""
        from acad.stats.core import mentee_output

        o = mentee_output(self.db, mentee)
        papers, abstracts, submitted, in_prep = o.papers, o.abstracts, o.submitted, o.in_prep
        parts = []
        if papers:
            parts.append(count(papers, "journal/conference publication"))
        if abstracts:
            parts.append(count(abstracts, "abstract"))
        if submitted:
            parts.append(count(submitted, "manuscript") + " submitted")
        if in_prep:
            parts.append(count(in_prep, "manuscript") + " in preparation")
        if not parts:
            return ""
        text = join_list(parts) + "."
        return text[0].upper() + text[1:]

    def mentee_row(self, m: Mentee) -> list[str]:
        role = m.mentoring_role or ""
        if m.meetings:
            role += f" ({m.meetings})"
        done = " ".join(x for x in (m.accomplishments, self.mentee_counts(m)) if x) or "None."
        cell = lines(
            e(f"{m.display_name} / {m.current_position}" if m.current_position
              else m.display_name),
            e(f"Career stage: {m.career_stage}") if m.career_stage else None,
            e(f"Mentoring role: {role}") if role else None,
            e(f"Accomplishments: {done}"),
        )
        return [periods(m, year), cell]

    # -- talks -------------------------------------------------------------------------------
    @staticmethod
    def talk_row(t: Talk) -> list[str]:
        title = ("(Scheduled) " if t.status == "scheduled" else "") + t.title
        if t.kind == "seminar":
            kind = t.series or "Seminar"
            series = None
        else:
            kind = TALK_KIND[t.kind]
            if t.recognition:
                kind += f" and {t.recognition}"
            series = t.series
        event = f"{t.event} ({t.event_abbrev})" if t.event and t.event_abbrev else t.event
        loc = t.location
        where = None
        if t.scope != "local" and loc.city:
            where = loc.city + (f", {loc.region}" if loc.region else
                                f", {loc.country}" if loc.country else "")
        venue = ", ".join(x for x in (series, event, t.host, t.institution, where) if x)
        return [year(t.date), lines(e(title), e(kind), e(venue + ".") if venue else None)]

    def talks(self, scope: str) -> list[list[str]]:
        talks = sorted((t for t in self.db.talks.values() if t.scope == scope
                        and t.status in ("delivered", "scheduled")), key=lambda t: t.sort_key())
        return [self.talk_row(t) for t in talks]

    # -- grants ------------------------------------------------------------------------------
    @staticmethod
    def grant_row(g: Grant) -> list[str]:
        venue = " ".join(x for x in (g.agency, g.number or g.mechanism) if x)
        role = f"#strong[{e(g.role)}]"
        if g.pi:
            role += e(f" ({'PI' if len(g.pi) == 1 else 'MPI'}: {', '.join(g.pi)})")
        is_pi = "principal investigator" in g.role.lower() or g.role.upper() in ("PI", "MPI")
        if is_pi and g.direct_costs:
            note = f" {g.costs_note}" if g.costs_note else ""
            role += e(f" (${g.direct_costs:,}{note})")
        status = ", ".join(x for x in (g.review, g.status_note) if x)
        return [span(g.start, g.end), lines(e(g.title), e(venue), role, e(g.description),
                                            e(status) if g.status == "submitted" else None)]

    # -- sections ----------------------------------------------------------------------------
    def build(self) -> dict[str, Any]:
        db = self.db
        sections: list[Section] = []

        def new(key: str, title: str) -> Section:
            s = Section(key, title)
            sections.append(s)
            return s

        s = new("education", "Education")
        s.table("education", [
            [mmyy(x.end), e(x.degree), lines(e(x.field), e(f"(Advisor: {', '.join(x.advisors)})")
                                              if x.advisors else None),
             lines(e(x.institution + ("," if x.location else "")), e(x.location))]
            for x in db.section("education.yaml")])

        s = new("training", "Postdoctoral Training")
        s.table("position", [
            [periods(x), e(x.title),
             lines(e(x.department), e(f"(PI: {' & '.join(x.mentors)})") if x.mentors else None),
             lines(e(x.institution + ("," if x.location else "")), e(x.location))]
            for x in db.section("training.yaml")])

        appts = db.section("appointments.yaml")

        def appointment_rows(kind: str, scope: str | None = None) -> list[list[str]]:
            rows = []
            chosen = (a for a in appts if a.kind == kind and (scope is None or a.scope == scope))
            for a in sorted(chosen, key=lambda a: a.first_start):
                title = a.title + (f" ({a.note})" if a.note else "")
                rows.append([periods(a), e(title), lines(e(a.division), e(a.department)),
                             lines(e(a.institution + ("," if a.location else "")),
                                   e(a.location))])
            return rows

        for key, kind, title in [
            ("faculty_appointments", "faculty", "Faculty Academic Appointments"),
            ("hospital_appointments", "hospital",
             "Appointments at Hospitals/Affiliated Institutions"),
            ("harvard_programs", "harvard_program",
             "Faculty Membership in Harvard Initiatives, Programs, Centers, and Institutes"),
            ("other_positions", "other_professional", "Other Professional Positions"),
        ]:
            new(key, title).table("position", appointment_rows(kind))

        s = new("leadership", "Major Administrative Leadership Positions")
        for scope, label in SCOPES:
            s.heading(label)
            s.table("position", appointment_rows("leadership", scope))

        s = new("committees", "Committee Service")
        for scope, label in SCOPES:
            s.heading(label)
            rows = []
            for c in sorted((c for c in db.section("committees.yaml") if c.scope == scope),
                            key=lambda c: c.first_start):
                undated = [r for r in c.roles if r.start is None]
                dated = [r for r in c.roles if r.start is not None]
                rows.append([periods(c), e(c.name),
                             lines(e(c.institution), *(e(r.title) for r in undated))])
                rows += [[span(r.start, r.end), "", e(r.title)] for r in dated]
            s.table("service", rows)

        s = new("societies", "Professional Societies")
        rows = []
        for soc in sorted(db.section("societies.yaml"), key=lambda x: x.first_start):
            name = f"{soc.name} ({soc.abbrev})" if soc.abbrev else soc.name
            rows.append([periods(soc), e(name), "Member"])
            rows += [[span(r.start, r.end), "", e(r.title)] for r in soc.roles]
        s.table("service", rows)

        s = new("grant_reviews", "Grant Review Activities")
        s.table("service", [
            [periods(g), lines(e(g.organization), e(g.committee)),
             lines(e({"ad_hoc": "Ad hoc Member", "permanent": "Permanent Member"}.get(
                 g.membership or "", "")), *(e(r.title) for r in g.roles))]
            for g in sorted(db.section("grant_reviews.yaml"), key=lambda g: g.first_start)])

        ed = db.editorial
        s = new("editorial", "Editorial Activities")
        s.heading("Ad hoc Reviewer")
        s.heading("Journal Review", 3)
        s.add({"type": "list", "items": [e(j) for j in ed.reviewer]})
        s.heading("Conference Review", 3)
        s.table("two", [[periods(c), e(f"{c.name} ({c.abbrev})" if c.abbrev else c.name)]
                        for c in sorted(ed.conference_reviewer, key=lambda c: c.first_start)])
        s.heading("Other Editorial Roles")
        s.table("editorial", [[periods(r), e(r.role), e(r.publication)]
                              for r in sorted(ed.roles, key=lambda r: r.first_start)])

        s = new("honors", "Honors and Prizes")
        s.table("honors", [
            [span(h.date, h.end) if h.end else mmyy(h.date), e(h.name),
             lines(*(e(x) for x in comma_break(h.organization))), e(h.achievement)]
            for h in sorted(db.section("honors.yaml"), key=lambda h: h.date.key)])

        s = new("funding", "Report of Funded and Unfunded Projects")
        grants = db.section("funding.yaml")
        today = self.today

        def is_current(g: Grant) -> bool:
            end = g.nce_end or g.end
            return end is None or end.key >= (today.year, today.month, today.day)

        def grant_table(keep: Callable[[Grant], bool]) -> None:
            chosen = sorted(((i, g) for i, g in enumerate(grants) if keep(g)),
                            key=lambda ig: (ig[1].start.key if ig[1].start else (9999, 0, 0),
                                            ig[0]))
            s.table("two", [self.grant_row(g) for _, g in chosen])

        research = [g for g in grants if g.kind == "research"]
        s.heading("Past")
        grant_table(lambda g: g in research and g.status == "funded" and not is_current(g))
        s.heading("Current")
        grant_table(lambda g: g in research and g.status == "funded" and is_current(g))
        s.heading("Projects Submitted for Funding")
        grant_table(lambda g: g.status == "submitted")
        s.heading("Training Grants and Mentored Trainee Grants")
        grant_table(lambda g: g.kind == "training" and g.status == "funded")
        s.heading("Current Unfunded Projects")
        grant_table(lambda g: g.kind == "unfunded" and is_current(g))

        s = new("local_teaching", "Report of Local Teaching and Training")
        teaching = db.section("teaching.yaml")
        s.heading("Teaching of Students in Courses")
        courses = sorted((t for t in teaching if t.kind == "course"), key=lambda t: t.first_start)
        for inst in dict.fromkeys(t.institution or "" for t in courses):
            s.heading(inst, 3)
            s.table("course", [[periods(t), lines(e(t.title), e(t.audience)),
                                lines(e(t.school), e(t.effort))]
                               for t in courses if (t.institution or "") == inst])
        for kind, title in [
            ("trainee_teaching", "Formal Teaching of Residents, Clinical Fellows and Research "
                                 "Fellows (Post-docs)"),
            ("clinical_supervision", "Clinical Supervisory and Training Responsibilities"),
            ("research_supervision", "Research Supervisory and Training Responsibilities"),
        ]:
            s.heading(title)
            s.table("course", [[periods(t), lines(e(t.title), e(t.audience)),
                                lines(e(t.institution), e(t.effort))]
                               for t in sorted(teaching, key=lambda t: t.first_start)
                               if t.kind == kind])
        s.heading("Formally Mentored Trainees")
        for category, label in MENTEE_GROUPS:
            s.heading(label, 3)
            group = [(i, m) for i, m in enumerate(db.mentees) if m.category == category]
            s.table("two", [self.mentee_row(m) for _, m in sorted(
                group, key=lambda im: (im[1].first_start.key, im[0]))])
        s.heading("Formal Teaching of Peers (e.g., CME and other continuing education courses)")
        s.table("course", [[periods(t), lines(e(t.title), e(t.audience)),
                            lines(e(t.institution), e(t.effort))]
                           for t in sorted(teaching, key=lambda t: t.first_start)
                           if t.kind == "peer_teaching"])
        s.heading("Local Invited Presentations")
        s.table("two", self.talks("local"))

        s = new("outside_teaching",
                "Report of Regional, National and International Invited Teaching and "
                "Presentations")
        for scope, label in SCOPES[1:]:
            s.heading(label)
            s.table("two", self.talks(scope))

        innovations = db.section("innovations.yaml")
        facts = db.facts

        def innovation_rows(kind: str) -> list[list[str]]:
            return [[lines(e(i.title), e(f"({span(i.start, i.end, year)})")),
                     lines(e(fill(i.description, facts)), *(e(u) for u in i.links))]
                    for i in sorted(innovations, key=lambda i: i.first_start) if i.kind == kind]

        clinical = db.section("clinical.yaml")
        s = new("clinical", "Report of Clinical Activities and Innovations")
        s.heading("Current Licensure and Certification")
        s.table("two", [[year(x.date), e(x.name)] for x in clinical.licensure])
        s.heading("Practice Activities")
        s.table("course", [[periods(x), e(x.activity), lines(e(x.location), e(x.level))]
                           for x in clinical.practice])
        s.heading("Clinical Innovations")
        s.table("innovation", innovation_rows("clinical"))

        new("teaching_innovations", "Report of Teaching and Education Innovations").table(
            "innovation", innovation_rows("teaching"))
        new("tech_innovations", "Report of Technological and Other Scientific Innovations").table(
            "innovation", innovation_rows("technological"))

        s = new("community", "Report of Education of Patients and Service to the Community")
        community = db.section("community.yaml")
        for kind, label in [("activity", "Activities"),
                            ("material", "Educational Material for Patients and the Lay "
                                         "Community"),
                            ("recognition", "Recognition")]:
            s.heading(label)
            s.table("two", [[periods(c), lines(e(c.title), e(c.organization), e(c.role),
                                               e(c.description))]
                            for c in community if c.kind == kind])

        s = new("scholarship", "Report of Scholarship")
        profile = db.profile
        legend = ("Equal contribution is marked with a “*” for co-first and co-senior authors. "
                  "First or co-first authors are marked with a “**” if I served as their "
                  "research advisor or co-advisor. Commentary reviews and awards are listed "
                  "below the entry.")
        intro = [e(legend)]
        if profile and profile.google_scholar:
            intro.append(e("Google Scholar: https://scholar.google.com/citations?user="
                           f"{profile.google_scholar}&hl=en"))
        if profile and profile.orcid:
            intro.append(e(f"ORCID: https://orcid.org/{profile.orcid}"))
        scholarship_blocks = [
            ("Peer-reviewed Scholarship", 2, None),
            ("Research Investigations", 3, None),
            ("Journal Articles", 4, self.journal_articles()),
            ("Full-length Conference Papers", 4, self.conference_papers()),
            ("Other Peer-reviewed Scholarship", 3,
             self.pubs(lambda p: p.type in ("book", "chapter", "other") and p.status in PUBLIC
                       and p.is_peer_reviewed)),
            ("Non-peer-reviewed Scholarship", 2, None),
            ("Reviews, Chapters, Monographs and Editorials", 3,
             self.pubs(lambda p: p.status in PUBLIC and (
                 p.type in ("book", "chapter") and not p.is_peer_reviewed
                 or p.type == "journal_article" and p.genre in ("review", "editorial")
                 and not p.is_peer_reviewed))),
            ("Letters to the Editors", 3, self.by_genre("letter")),
            ("Case Reports", 3, self.by_genre("case_report")),
            ("Dissertation and Thesis", 2, self.theses()),
            ("Preprints", 2, self.preprints()),
            ("Abstracts, Poster Presentations and Exhibits Presented at Professional Meetings",
             2, self.abstracts()),
        ]
        body = Section("scholarship", "")
        for title, level, pubs in scholarship_blocks:
            body.heading(title, level)
            if pubs is not None:
                supported = [p for p in pubs if p.type in
                             ("journal_article", "conference_paper", "abstract", "preprint",
                              "thesis")]
                body.add(self.citations(supported))
        if body.blocks:
            s.add({"type": "text", "text": BR.join(intro), "size": "small"})
            s.blocks += body.blocks

        new("narrative", "Narrative Report")

        out_sections = []
        for sec in sections:
            if not self.config.shows(sec.key):
                continue
            extra = None
            if self.cv_dir is not None:
                name = "narrative.typ" if sec.key == "narrative" else f"extra/{sec.key}.typ"
                if (self.cv_dir / name).exists():
                    # root-based, so the layout can be compiled from anywhere in the record
                    try:
                        rel = (self.cv_dir / name).relative_to(self.db.paths.root)
                        extra = "/" + rel.as_posix()
                    except ValueError:
                        extra = name
            j = sec.to_json(extra)
            if j is not None:
                out_sections.append(j)

        return {
            "meta": self.meta(),
            "numbers": self.numbers(),
            "facts": {k: {"value": show(f), "as_of": show(f, as_of=True)}
                      for k, f in facts.items()},
            "sections": out_sections,
        }

    def meta(self) -> dict[str, Any]:
        p = self.db.profile
        assert p is not None
        return {
            "date_prepared": f"{self.today:%B} {self.today.day}, {self.today.year}",
            "name": e(p.display_name or p.name),
            "author": p.name,  # plain text, for the PDF's metadata
            "office_address": [e(x) for x in p.office_address],
            "work_phone": e(p.work_phone),
            "work_email": e(p.work_email),
            "homepage": p.homepage,
        }


def write_data(cv: HarvardCV, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cv.build(), indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    return path
