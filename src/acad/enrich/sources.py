"""Crossref and NCBI lookups, normalized into plain dicts our records understand."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any

from acad.enrich.http import Http
from acad.models.common import PartialDate

CROSSREF = "https://api.crossref.org/works/"
IDCONV = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"


@dataclass
class Found:
    """What Crossref says about one DOI, in our terms. Missing values are None."""

    doi: str
    type: str | None = None  # crossref type: journal-article, proceedings-article, posted-content
    title: str | None = None
    authors: list[tuple[str, str]] = field(default_factory=list)  # (family, given)
    container: str | None = None
    container_short: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    article_number: str | None = None
    published: PartialDate | None = None  # print/issue date (month precision) or posting date
    online: PartialDate | None = None
    publisher: str | None = None
    issn: list[str] = field(default_factory=list)
    event_start: PartialDate | None = None
    event_name: str | None = None
    event_location: str | None = None  # "London, United Kingdom"
    event_acronym: str | None = None
    server: str | None = None  # preprints: bioRxiv, medRxiv, Research Square, ...
    abstract: str | None = None
    license: str | None = None  # CC licence of the version of record from day one, "cc-by-nc"
    url: str | None = None


def _date(parts: Any, precision: str = "day") -> PartialDate | None:
    try:
        p = parts["date-parts"][0]
    except (KeyError, IndexError, TypeError):
        return None
    if not p or p[0] is None:
        return None
    year, month, day = (list(p) + [None, None])[:3]
    if precision == "month":
        day = None
    return PartialDate(int(year), int(month) if month else None,
                       int(day) if (day and month) else None)


def _first(values: Any) -> str | None:
    return values[0].strip() if isinstance(values, list) and values else None


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"<[^>]+>", "", text)  # Crossref titles sometimes carry JATS/MathML tags
    text = html.unescape(text)  # and entities: "Epilepsy &amp; Behavior"
    return re.sub(r"\s+", " ", text).strip()


def _abstract(text: str | None) -> str | None:
    text = re.sub(r"<jats:title>.*?</jats:title>", " ", text or "", flags=re.S)
    text = re.sub(r"</jats:p>\s*<jats:p>", "\n\n", text)
    paragraphs = [_clean(p) for p in re.sub(r"<[^>]+>", "", text).split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p) or None


def _license(items: Any) -> str | None:
    """The version-of-record CC licence with no delay, as a short code: cc-by-nc-nd."""
    for item in items or []:
        url = item.get("URL") or ""
        m = re.search(r"creativecommons\.org/(?:licenses/([a-z-]+)|publicdomain/zero)", url)
        if m and item.get("content-version") in ("vor", None) and not item.get("delay-in-days"):
            return f"cc-{m.group(1)}" if m.group(1) else "cc0"
    return None


def crossref(http: Http, doi: str) -> Found | None:
    body = http.get("crossref", CROSSREF + doi, {"mailto": http.require_email()}, pace=0.1)
    if body is None:
        return None
    m = body["message"]
    page = (m.get("page") or "").strip() or None
    article = (m.get("article-number") or "").strip() or None
    pages = page if page and "-" in page else None
    if page and not pages and not article:
        article = page
    if m.get("type") == "posted-content":
        published = _date(m.get("posted")) or _date(m.get("issued"))
        online = None
    else:
        published = _date(m.get("published-print"), "month")
        online = _date(m.get("published-online"))
        if published is None and online is None:
            published = _date(m.get("issued"), "month")
    event = m.get("event") or {}
    return Found(
        doi=doi, type=m.get("type"), title=_clean(_first(m.get("title"))),
        authors=[(a.get("family", "") or a.get("name", ""), a.get("given", ""))
                 for a in m.get("author", [])],
        container=_clean(_first(m.get("container-title"))),
        container_short=_clean(_first(m.get("short-container-title"))),
        volume=(m.get("volume") or None), issue=(m.get("issue") or None),
        pages=pages, article_number=article, published=published, online=online,
        publisher=m.get("publisher"), issn=m.get("ISSN", []),
        event_start=_date(event.get("start")), event_name=_clean(event.get("name")),
        event_location=event.get("location") or None, event_acronym=event.get("acronym") or None,
        server=_first([i.get("name") for i in m.get("institution") or [] if i.get("name")]),
        abstract=_abstract(m.get("abstract")), license=_license(m.get("license")),
        url=m.get("URL"),
    )


def pubmed_ids(http: Http, dois: list[str]) -> dict[str, tuple[str | None, str | None]]:
    """DOI (lower case) -> (PMID, PMCID), via the NCBI ID converter, 100 DOIs per request."""
    out: dict[str, tuple[str | None, str | None]] = {}
    email = http.require_email()
    for i in range(0, len(dois), 100):
        batch = sorted(dois[i:i + 100])
        body = http.get("ncbi", IDCONV, {"ids": ",".join(batch), "format": "json",
                                         "tool": "acad", "email": email}, pace=0.4)
        for rec in (body or {}).get("records", []):
            if rec.get("status") == "error":
                continue
            doi = (rec.get("doi") or rec.get("requested-id") or "").lower()
            pmid = str(rec["pmid"]) if rec.get("pmid") else None
            out[doi] = (pmid, rec.get("pmcid"))
    return out
