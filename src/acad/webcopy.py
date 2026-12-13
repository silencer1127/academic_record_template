"""What the PDF icon on the website opens for a paper, decided at every build from
the paper's `oa`, the files in files/<ID>/ and today's date. Nothing is stored in the record:
a copy appears once an embargo ends or a file is added, at the next build.

The icon opens a file we host (compressed and copied to the web folder), in this order among the
files the tier allows: publisher.pdf, author.pdf, pmc.pdf (the PMC copy, downloaded by you).

  gold                   publisher.pdf, else author.pdf / pmc.pdf meanwhile (publisher.pdf is
                         reported missing until you add it, then it replaces the others)
  green, embargo over    author.pdf (a warning if absent), else pmc.pdf (missing if PMC has a
                         public copy and pmc.pdf is absent)
  green, embargo running nothing hosted
  bronze, closed         nothing hosted: a free PMC copy may not be ours to re-host

When nothing is hosted, the icon opens the PMC copy online if there is a public one, else there
is no icon. `oa.web` overrides: publisher / author / pmc host that file (the embargo still
applies); link opens `oa.link`; none removes the icon.

The embargo counts from the online date, else the published date; a partial date counts from
the end of its month or year, so nothing is posted early. A green or bronze paper without an
`embargo` is never posted. A PMC copy counts as public when the paper has a `pmcid`, except
within 12 months of publication for papers published before 2025-07-01 (NIH allowed a 12-month
PMC delay until then; since then, none).
"""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass, field
from typing import Literal

from acad.models.common import EMBARGOED, PartialDate
from acad.models.publication import Publication

Source = Literal["publisher", "author", "pmc"]
PAPER_TYPES = ("journal_article", "conference_paper")
NIH_ZERO_EMBARGO = dt.date(2025, 7, 1)
ORDER: tuple[Source, ...] = ("publisher", "author", "pmc")


@dataclass
class Need:
    level: Literal["missing", "warning"]
    file: str  # "pmc.pdf"
    why: str
    url: str | None = None  # where to get it


@dataclass
class WebPdf:
    source: Source | None  # the file compressed and copied to the web folder
    url: str | None  # what the icon opens when nothing is hosted
    available: dt.date | None = None  # when a green/bronze embargo ends
    needs: list[Need] = field(default_factory=list)

    @property
    def icon(self) -> bool:
        return bool(self.source or self.url)


def add_months(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.month - 1 + months, 12)
    year, month = day.year + y, m + 1
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def first_published(pub: Publication) -> PartialDate | None:
    return pub.date.online or pub.date.published


def available_from(pub: Publication) -> dt.date | None:
    """The day a green/bronze copy may appear; None if the embargo or the date is unknown."""
    if not pub.oa or pub.oa.status not in EMBARGOED or pub.oa.embargo is None:
        return None
    start = first_published(pub)
    return add_months(start.last_day(), pub.oa.embargo) if start else None


def pmc_pdf(pub: Publication, today: dt.date | None = None) -> str | None:
    """The PMC copy's PDF (PMC redirects /pdf/ to the file), if it is public."""
    if not pub.ids.pmcid:
        return None
    today = today or dt.date.today()
    start = first_published(pub)
    if start and start.last_day() < NIH_ZERO_EMBARGO and \
            today < add_months(start.last_day(), 12):
        return None
    return f"https://pmc.ncbi.nlm.nih.gov/articles/{pub.ids.pmcid}/pdf/"


def web_pdf(pub: Publication, have: set[str], today: dt.date | None = None) -> WebPdf | None:
    """`have`: the source variants in files/<ID>/ ('publisher', 'author', 'pmc', ...). None for
    records that never get a PDF icon (not a published paper, or no `oa` yet)."""
    if pub.type not in PAPER_TYPES or pub.status != "published" or not pub.oa:
        return None
    today = today or dt.date.today()
    oa = pub.oa
    available = available_from(pub)
    over = oa.status not in EMBARGOED or (available is not None and today >= available)
    pmc = pmc_pdf(pub, today)
    doi = f"https://doi.org/{pub.ids.doi}" if pub.ids.doi else None
    needs: list[Need] = []

    if oa.web == "none":
        return WebPdf(None, None, available)
    if oa.web == "link":
        return WebPdf(None, oa.link or pmc or doi, available)
    if oa.web in ORDER:  # your choice of file
        allowed: list[Source] = [oa.web] if over else []
        if over and oa.web not in have:
            needs.append(Need("missing", f"{oa.web}.pdf", "chosen by `oa.web`",
                              {"publisher": doi, "pmc": pmc}.get(oa.web)))
    elif oa.status == "gold":
        allowed = ["publisher", "author", "pmc"]
        if "publisher" not in have:
            needs.append(Need("missing", "publisher.pdf", "gold: the website shows the "
                              "publisher's version", doi))
    elif oa.status == "green" and over:
        allowed = ["author", "pmc"]
        if "author" not in have:
            needs.append(Need("warning", "author.pdf", "green: your accepted manuscript is not "
                              "in the folder" + (" (the PMC copy is used)" if pmc else "")))
            if pmc and "pmc" not in have:
                needs.append(Need("missing", "pmc.pdf", "green without author.pdf: download "
                                  "the PMC copy", pmc))
    else:  # green under embargo, bronze, closed
        allowed = []

    source = next((s for s in allowed if s in have), None)
    return WebPdf(source, None if source else pmc, available, needs)


def embargo_ending(pubs: list[Publication], today: dt.date | None = None,
                   within: int = 90) -> list[tuple[Publication, dt.date]]:
    """Green/bronze papers whose embargo ends in the next `within` days: rebuild then."""
    today = today or dt.date.today()
    out = []
    for pub in pubs:
        day = available_from(pub)
        if day and today < day <= today + dt.timedelta(days=within):
            out.append((pub, day))
    return sorted(out, key=lambda x: x[1])
