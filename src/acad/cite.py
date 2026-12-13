"""Citation engine: HMS style, which follows ICMJE/NLM.

A citation is built as a list of `Run`s (text with a style: plain, bold, superscript), so the
same result can be written as Typst, HTML, or plain text by `acad.writers`. Formatting rules
live here and are tested; templates only lay the result out.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from acad.models.common import Author, PartialDate
from acad.models.publication import Commentary, Event, Publication

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DASH = "–"  # en dash for page ranges

THESIS_KIND = {  # degree -> ICMJE bracket label
    "Ph.D.": "dissertation",
    "M.S.": "master's thesis",
    "B.E.": "undergraduate thesis",
    "B.S.": "undergraduate thesis",
}


@dataclass(frozen=True)
class Run:
    text: str
    style: Literal["plain", "bold", "sup"] = "plain"


@dataclass
class Citation:
    """One formatted entry: the citation line, an optional link line, and nested entries
    (commentaries, awards) shown under it."""

    id: str
    runs: list[Run]
    link: str | None = None
    children: list[Citation] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Plain text (superscripts as-is), handy for tests and comparisons."""
        return "".join(r.text for r in self.runs)


@dataclass(frozen=True)
class Style:
    journal_names: Literal["full", "abbrev"] = "full"
    max_authors: int = 50  # above this the list is shortened (rule to be added when needed)
    equal_marker: str = "*"  # co-first / co-senior
    mentee_marker: str = "**"  # mentee first or co-first author; combined as "*,**" if both
    thesis_awards: bool = False  # thesis awards are already listed under Honors
    abstract_links: bool = False  # abstract URLs are bookkeeping only and often expire


IsMe = Callable[[Author], bool]


# ---------------------------------------------------------------------------------------------
# Small pieces
# ---------------------------------------------------------------------------------------------


def initials(given: str) -> str:
    """'Brian L.' -> 'BL'; 'Wen-Ming' -> 'WM'; 'W. Dale' -> 'WD'."""
    out = []
    for token in re.split(r"[\s\-]+", given.strip()):
        token = token.strip(".,()")
        if token:
            out.append(token[0].upper())
    return "".join(out)


def author_name(author: Author) -> str:
    """ICMJE form: 'Doe, Jane A.' -> 'Doe JA'. Group authors are kept as written."""
    if author.group:
        return author.name
    last, _, given = author.name.partition(",")
    ini = initials(given)
    return f"{last.strip()} {ini}" if ini else last.strip()


def page_range(pages: str) -> str:
    """ICMJE elision: '1549-1558' -> '1549-58'; '117-131' -> '117-31'; '198-205' kept."""
    parts = re.split(r"\s*[-–—]+\s*", pages.strip())
    if len(parts) != 2:
        return pages.strip()
    start, end = parts
    if start.isdigit() and end.isdigit() and len(start) == len(end):
        i = 0
        while i < len(end) - 1 and start[i] == end[i]:
            i += 1
        end = end[i:]
    return f"{start}{DASH}{end}"


def sentence(text: str) -> str:
    """Add a closing period unless the text already ends in . ? or !"""
    text = text.strip()
    return text if text[-1:] in ".?!" else text + "."


def month_year(d: PartialDate | None) -> str:
    if d is None:
        return ""
    return f"{d.year} {MONTHS[d.month - 1]}" if d.month else str(d.year)


def place(event: Event | None) -> str:
    if event is None:
        return ""
    return ", ".join(x for x in (event.city, event.region, event.country) if x)


def doi_link(doi: str | None, url: str | None) -> str | None:
    return f"https://doi.org/{doi}" if doi else url


def venue_name(venue, style: Style) -> str:
    if venue is None:
        return ""
    if style.journal_names == "abbrev" and venue.abbrev:
        return venue.abbrev.replace(".", "")  # NLM abbreviations carry no periods
    return venue.name


# ---------------------------------------------------------------------------------------------
# Authors
# ---------------------------------------------------------------------------------------------


def author_runs(authors: list[Author], is_me: IsMe, style: Style) -> list[Run]:
    runs: list[Run] = []
    for i, a in enumerate(authors):
        if i:
            runs.append(Run(", "))
        runs.append(Run(author_name(a), "bold" if is_me(a) else "plain"))
        marks = []
        if a.equal:
            marks.append(style.equal_marker)
        if a.mentee and (i == 0 or a.equal == "first"):
            marks.append(style.mentee_marker)
        if marks:
            runs.append(Run(",".join(marks), "sup"))
    runs.append(Run(". "))
    return runs


# ---------------------------------------------------------------------------------------------
# Per type
# ---------------------------------------------------------------------------------------------


def _journal_tail(journal: str, year: int | None, volume: str | None, issue: str | None,
                  pages: str | None, article: str | None, status: str) -> str:
    """'Brain. 2018;141(1):117-31.' with every part optional."""
    if status in ("accepted", "in_press"):
        return f"{journal}. In press." if journal else "In press."
    loc = ""
    if volume:
        loc = volume + (f"({issue})" if issue else "")
    elif issue:
        loc = f"({issue})"
    where = page_range(pages) if pages else (article or "")
    tail = str(year) if year else ""
    if loc:
        tail += f";{loc}"
    if where:
        tail += f":{where}"
    parts = [p for p in (journal, tail) if p]
    return sentence(". ".join(parts)) if parts else ""


def _year(dates) -> int | None:
    d = dates.published or dates.online
    return d.year if d else None


def journal_citation(pub: Publication, is_me: IsMe, style: Style) -> list[Run]:
    tail = _journal_tail(venue_name(pub.journal, style), _year(pub.date), pub.volume, pub.issue,
                         pub.pages, pub.article_number, pub.status)
    return [*author_runs(pub.authors, is_me, style), Run(f"{sentence(pub.title)} {tail}".strip())]


def conference_citation(pub: Publication, is_me: IsMe, style: Style) -> list[Run]:
    """Title. Proceedings; 2017 Apr; City, Country. p. 476-80."""
    venue = pub.proceedings.name if pub.proceedings else (pub.event.name if pub.event else "")
    venue = re.sub(r"\bProc\.", "Proc", venue)
    when = month_year((pub.event.start if pub.event else None) or pub.date.published)
    bits = "; ".join(x for x in (venue, when, place(pub.event)) if x)
    text = f"{sentence(pub.title)} {sentence(bits)}" if bits else sentence(pub.title)
    if pub.pages:
        text += f" p. {page_range(pub.pages)}."
    return [*author_runs(pub.authors, is_me, style), Run(text)]


def abstract_citation(pub: Publication, is_me: IsMe, style: Style) -> list[Run]:
    """Title. Meeting; 2021 Jun; City, Country."""
    event = pub.event
    when = month_year((event.start if event else None) or pub.date.published)
    bits = "; ".join(x for x in (event.name if event else "", when, place(event)) if x)
    return [*author_runs(pub.authors, is_me, style), Run(f"{sentence(pub.title)} {sentence(bits)}")]


def preprint_citation(pub: Publication, is_me: IsMe, style: Style) -> list[Run]:
    """Title. bioRxiv, 2025."""
    server = pub.server.name if pub.server else ""
    year = _year(pub.date)
    tail = sentence(f"{server}, {year}" if year else server)
    return [*author_runs(pub.authors, is_me, style), Run(f"{sentence(pub.title)} {tail}")]


def _thesis_place(location: str | None) -> str:
    """'Los Angeles, CA' -> 'Los Angeles (CA)'."""
    if not location:
        return ""
    city, _, region = location.partition(",")
    return f"{city.strip()} ({region.strip()})" if region else city.strip()


def thesis_citation(pub: Publication, is_me: IsMe, style: Style) -> list[Run]:
    """Title [dissertation]. [Los Angeles (CA)]. School; 2019. 254p."""
    info = pub.thesis
    assert info is not None
    kind = THESIS_KIND.get(info.degree, "thesis")
    text = f"{pub.title.strip().rstrip('.')} [{kind}]."
    where = _thesis_place(info.location)
    if where:
        text += f" [{where}]."
    year = _year(pub.date)
    text += f" {info.school}" + (f"; {year}." if year else ".")
    if info.pages:
        text += f" {info.pages}p."
    return [*author_runs(pub.authors, is_me, style), Run(text)]


def commentary_citation(c: Commentary, parent: str, is_me: IsMe, style: Style) -> Citation:
    runs: list[Run] = []
    if c.authors:
        runs += author_runs(c.authors, is_me, style)
    text = sentence(c.title) if c.title else ""
    tail = _journal_tail(venue_name(c.journal, style), _year(c.date), c.volume, c.issue, c.pages,
                         c.article_number, "published")
    text = " ".join(x for x in (text, tail) if x)
    if not text and c.kind:
        text = c.kind
    runs.append(Run(text))
    return Citation(f"{parent}/commentary", runs, doi_link(c.ids.doi, c.links.url))


BUILDERS = {
    "journal_article": journal_citation,
    "conference_paper": conference_citation,
    "abstract": abstract_citation,
    "preprint": preprint_citation,
    "thesis": thesis_citation,
}


def cite(pub: Publication, is_me: IsMe, style: Style | None = None) -> Citation:
    """Format one record, with its commentaries and awards as nested entries."""
    style = style or Style()
    build = BUILDERS.get(pub.type)
    if build is None:
        raise NotImplementedError(f"no citation format for {pub.type!r} yet ({pub.id})")
    link = doi_link(pub.ids.doi, pub.links.url)
    if pub.type == "abstract" and not style.abstract_links:
        link = None
    children = [commentary_citation(c, pub.id, is_me, style) for c in pub.commentaries]
    if pub.type != "thesis" or style.thesis_awards:
        children += [Citation(f"{pub.id}/award", [Run(a)]) for a in pub.awards]
    return Citation(pub.id, build(pub, is_me, style), link, children)
