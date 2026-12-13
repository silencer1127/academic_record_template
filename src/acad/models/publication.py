"""Scholarly works: one YAML file per record in data/publications/."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from acad.models.common import EMBARGOED, Author, Model, OAStatus, PartialDate
from acad.models.person import PersonName

PubType = Literal[
    "journal_article", "conference_paper", "abstract", "preprint", "thesis", "book", "chapter",
    "other",
]
Genre = Literal[
    "research", "review", "editorial", "letter", "case_report", "guideline", "educational",
    "consortium", "other",
]
Status = Literal[
    "in_preparation", "on_hold", "submitted", "revision", "accepted", "in_press", "published",
    "posted",
]

# Which statuses make sense for each type.
ALLOWED_STATUS: dict[str, set[str]] = {
    "journal_article": {"in_preparation", "on_hold", "submitted", "revision", "accepted",
                        "in_press", "published"},
    "conference_paper": {"in_preparation", "on_hold", "submitted", "revision", "accepted",
                         "in_press", "published"},
    "book": {"in_preparation", "on_hold", "submitted", "accepted", "in_press", "published"},
    "chapter": {"in_preparation", "on_hold", "submitted", "accepted", "in_press", "published"},
    "other": {"in_preparation", "on_hold", "submitted", "accepted", "in_press", "published"},
    "abstract": {"submitted", "accepted", "published"},
    "preprint": {"submitted", "posted"},
    "thesis": {"in_preparation", "published"},
}

# Records whose `followed_by` may point to a later full publication, and what it may point to.
FOLLOWED_BY_TARGETS: dict[str, set[str]] = {
    "abstract": {"journal_article", "conference_paper"},
    "preprint": {"journal_article", "conference_paper"},
    "conference_paper": {"journal_article"},
}

# A followed_by target counts only in one of these statuses.
FOLLOW_UP_STATUSES = {"accepted", "in_press", "published"}

# Statuses meaning "publicly available".
PUBLIC_STATUSES = {"published", "in_press", "accepted", "posted"}
# Statuses meaning "not yet out" (manuscripts).
MANUSCRIPT_STATUSES = {"in_preparation", "on_hold", "submitted", "revision"}


class Venue(Model):
    name: str
    abbrev: str | None = None


class Event(Model):
    """A meeting or conference."""

    name: str
    abbrev: str | None = None
    city: str | None = None
    region: str | None = None  # state / province
    country: str | None = None
    start: PartialDate | None = None
    end: PartialDate | None = None


class ThesisInfo(Model):
    degree: str  # e.g. "Ph.D.", "M.S.", "B.E."
    school: str
    location: str | None = None
    program: str | None = None
    advisors: list[PersonName] = Field(default_factory=list)
    committee: list[PersonName] = Field(default_factory=list)
    pages: int | None = None


class PubDates(Model):
    # Issue/print date (preprints: posting date). This is the citation year.
    published: PartialDate | None = None
    online: PartialDate | None = None  # epub ahead of print
    submitted: PartialDate | None = None
    accepted: PartialDate | None = None


class Ids(Model):
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    arxiv: str | None = None
    openalex: str | None = None
    isbn: str | None = None


class Links(Model):
    url: str | None = None
    code: str | None = None
    video: str | None = None
    slides: str | None = None
    data: str | None = None


class OpenAccess(Model):
    """Your decision for this paper. The venue's defaults only pre-fill it when the
    paper is added; later changes to venues.yaml never touch it. What the website shows is
    derived from it at each build (acad.webcopy), so a copy appears once the embargo ends."""

    status: OAStatus
    # months from first publication (online date, else published date) until the accepted
    # manuscript may go on your homepage (green) or the publisher's version is free (bronze);
    # 0 = at once. Only for green and bronze.
    embargo: int | None = Field(default=None, ge=0)
    license: str | None = None  # e.g. "cc-by"
    checked: PartialDate | None = None
    # What the PDF icon opens, instead of the choice derived from status:
    # publisher / author / pmc host that file from files/<ID>/; link opens `link`; none = no icon
    web: Literal["publisher", "author", "pmc", "link", "none"] | None = None
    link: str | None = None  # the URL the PDF icon opens with `web: link`

    @model_validator(mode="after")
    def _embargo_only_when_embargoed(self) -> OpenAccess:
        if self.embargo is not None and self.status not in EMBARGOED:
            raise ValueError(f"embargo is only for {' and '.join(EMBARGOED)}, not "
                             f"{self.status}: remove it")
        return self


class Commentary(Model):
    """A work by others commenting on this one (News & Views, editorial, F1000 selection, ...)."""

    kind: str | None = None  # "News & Views", "Editorial", "Selected as 'Must Read' by F1000"
    authors: list[Author] = Field(default_factory=list)
    title: str | None = None
    journal: Venue | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    article_number: str | None = None
    date: PubDates = Field(default_factory=PubDates)
    ids: Ids = Field(default_factory=Ids)
    links: Links = Field(default_factory=Links)


class Publication(Model):
    id: str
    type: PubType
    genre: Genre = "research"
    peer_reviewed: bool | None = None  # None = default for the type/genre (see is_peer_reviewed)
    status: Status
    title: str
    authors: list[Author] = Field(min_length=1)

    # where it appeared
    journal: Venue | None = None  # journal_article
    server: Venue | None = None  # preprint (bioRxiv, arXiv, ...)
    proceedings: Venue | None = None  # conference_paper (book title of the proceedings)
    event: Event | None = None  # conference_paper, abstract
    book: Venue | None = None  # chapter (book title)
    editors: list[Author] = Field(default_factory=list)
    edition: str | None = None
    thesis: ThesisInfo | None = None
    publisher: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None  # "786-790"
    article_number: str | None = None  # "e70352"
    abstract_number: str | None = None  # meeting abstract/poster number

    date: PubDates = Field(default_factory=PubDates)
    ids: Ids = Field(default_factory=Ids)
    links: Links = Field(default_factory=Links)
    oa: OpenAccess | None = None

    # abstracts only
    presentation: Literal["poster", "oral"] | None = None
    presenter: PersonName | None = None  # "Last, Given" of whoever presented

    awards: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    abstract: str | None = None
    commentaries: list[Commentary] = Field(default_factory=list)
    followed_by: list[str] = Field(default_factory=list)  # IDs, or "external"
    notes: str | None = Field(default=None, json_schema_extra={"private": True})

    # -- per-type rules (structure only; cross-record checks live in acad.validate) ----------
    @model_validator(mode="after")
    def _type_rules(self) -> Publication:
        t = self.type
        problems: list[str] = []
        if self.status not in ALLOWED_STATUS[t]:
            problems.append(
                f"status {self.status!r} is not used for {t} "
                f"(allowed: {', '.join(sorted(ALLOWED_STATUS[t]))})"
            )
        if self.followed_by and t not in FOLLOWED_BY_TARGETS:
            problems.append("followed_by is only for abstracts, preprints and conference papers")
        if "external" in self.followed_by and len(self.followed_by) > 1:
            problems.append("followed_by: 'external' cannot be combined with IDs")
        if (self.presentation or self.presenter) and t != "abstract":
            problems.append("presentation/presenter are only for abstracts")
        published = self.status in PUBLIC_STATUSES
        if t == "journal_article" and published and self.journal is None:
            problems.append("a published journal article needs `journal`")
        if t == "preprint" and self.server is None:
            problems.append("a preprint needs `server`")
        if t == "abstract" and self.event is None:
            problems.append("an abstract needs `event`")
        if t == "conference_paper" and published and not (self.event or self.proceedings):
            problems.append("a published conference paper needs `event` or `proceedings`")
        if t == "thesis" and self.thesis is None:
            problems.append("a thesis needs a `thesis` block")
        if t == "chapter" and published and self.book is None:
            problems.append("a published chapter needs `book`")
        problems += _equal_contribution_problems(self.authors)
        if problems:
            raise ValueError("; ".join(problems))
        return self

    # -- derived properties --------------------------------------------------------------
    @property
    def is_peer_reviewed(self) -> bool:
        if self.peer_reviewed is not None:
            return self.peer_reviewed
        if self.type in ("journal_article", "conference_paper"):
            return self.genre not in ("letter", "case_report", "editorial")
        return False

    @property
    def is_manuscript(self) -> bool:
        return self.status in MANUSCRIPT_STATUSES

    @property
    def year(self) -> int | None:
        d = self.date.published or self.date.online or self.date.accepted or self.date.submitted
        return d.year if d else None

    def sort_key(self) -> tuple:
        """Chronological: citation date, then online date, then DOI, then ID."""
        missing = (9999, 99, 99)  # undated records sort last
        pub = self.date.published.key if self.date.published else missing
        online = self.date.online.key if self.date.online else missing
        return (pub, online, (self.ids.doi or "").lower(), self.id)


def _equal_contribution_problems(authors: list[Author]) -> list[str]:
    """Co-first authors must be a leading block, co-senior authors a trailing block, 2+ each."""
    problems = []
    n = len(authors)
    first = [i for i, a in enumerate(authors) if a.equal == "first"]
    senior = [i for i, a in enumerate(authors) if a.equal == "senior"]
    if first and (first != list(range(len(first))) or len(first) < 2):
        problems.append("equal: first must mark 2+ authors at the start of the list")
    if senior and (senior != list(range(n - len(senior), n)) or len(senior) < 2):
        problems.append("equal: senior must mark 2+ authors at the end of the list")
    return problems
