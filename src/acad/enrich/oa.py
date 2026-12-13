"""`acad oa-check`: suggest each published paper's `oa` (tier and embargo) from OpenAlex and its
venue, for you to review in a sheet.

  gold    a fully open-access venue (venues.yaml `model` gold/diamond) whose publisher's version
          carries a Creative Commons licence (OpenAlex, publisher location). In a hybrid or
          subscription journal a listed licence is NOT trusted: publishers deposit one even for
          paywalled papers (PNAS), so only you know whether OA was bought; it is flagged instead,
          and a paper you already marked gold stays gold.
  green   the venue's policy lets you post the accepted manuscript on your own website, after
          `embargo` months (the website route's embargo)
  bronze  not green, but OpenAlex finds the publisher's version free to read without an open
          licence; you enter the publisher's free-after delay as the embargo
  closed  none of these

Suggestions are never written silently: `oa-check` writes a report and a review sheet
(build/reports/oa-review.csv); you correct the sheet's `status`, `embargo` and `license` columns
and `acad oa-check --apply` writes exactly those into each paper.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap

from acad import yamlio
from acad.db import Database
from acad.enrich.enrich import FIELD_ORDER, _insert, _plain, yaml_value
from acad.enrich.http import Http
from acad.enrich.policy import suggest_oa
from acad.models.common import EMBARGOED, PartialDate
from acad.models.publication import OpenAccess, Publication
from acad.venues import find, pub_venue

OPENALEX_WORKS = "https://api.openalex.org/works/doi:"
CHECKED_TYPES = ("journal_article", "conference_paper")
STATUSES = ("gold", "bronze", "green", "closed")


@dataclass
class Work:
    """OpenAlex's view of one paper."""

    id: str | None = None
    oa_status: str | None = None  # gold / diamond / hybrid / bronze / green / closed
    license: str | None = None  # licence of the publisher's version, e.g. "cc-by"
    in_pmc: bool = False


@dataclass
class Row:
    id: str
    year: str
    venue: str
    current: str  # the record now, e.g. "green, 12 mo"
    suggested: str  # likewise, from OpenAlex and the venue
    status: str  # what --apply writes (pre-filled); you edit it
    embargo: str  # months, for green and bronze; blank otherwise
    license: str
    why: str
    pmc: str  # a free copy at PubMed Central, whatever the tier
    openalex: str
    openalex_license: str
    openalex_id: str = ""

    @property
    def sheet(self) -> str:
        return show(self.status, self.embargo)

    @property
    def differs(self) -> bool:
        return self.sheet != self.current


def show(status: str | None, embargo: int | str | None) -> str:
    if not status:
        return ""
    return f"{status}, {embargo} mo" if status in EMBARGOED and embargo not in (None, "") \
        else status


def openalex_work(http: Http, doi: str) -> Work | None:
    body = http.get("openalex", OPENALEX_WORKS + doi.lower(),
                    {"mailto": http.require_email()}, pace=0.2)
    if not body:
        return None
    primary = body.get("primary_location") or {}
    in_pmc = any("PubMed Central" in ((loc.get("source") or {}).get("display_name") or "")
                 for loc in body.get("locations") or [])
    wid = (body.get("id") or "").rsplit("/", 1)[-1] or None
    return Work(id=wid, oa_status=(body.get("open_access") or {}).get("oa_status"),
                license=primary.get("license"), in_pmc=in_pmc)


def suggest(pub: Publication, work: Work | None,
            venue: Any) -> tuple[str | None, int | None, str | None, str]:
    """(status, embargo, license, why) for one paper."""
    lic = work.license if work else None
    open_lic = bool(lic and lic.lower().startswith("cc"))
    model = venue.model if venue else None
    if open_lic and model in ("gold", "diamond"):
        return "gold", None, lic, f"{model} journal, publisher's version under {lic}"
    if open_lic:
        why = (f"metadata lists {lic}, but in a {model or 'non-OA'} venue that is gold only if "
               f"OA was bought - check the article page")
    elif work is None:
        why = "no DOI" if not pub.ids.doi else "not found in OpenAlex"
    else:
        why = f"OpenAlex: {work.oa_status or 'unknown'}"
    if venue is None:
        return None, None, None, f"{why}; venue not in venues.yaml"
    if model in ("gold", "diamond"):  # the policy lists no route for an unlicensed paper
        return None, None, None, (f"{why}; the venue is fully open access ({model}) but no open "
                                  f"licence was found for this paper (published before the "
                                  f"switch?) - check by hand")
    status, months, reason = suggest_oa(None, venue.policy)  # not OA, so ignore the model
    if status is None:
        status = venue.oa_default
        months = venue.embargo_default if status in EMBARGOED else None
        reason = f"venue default ({show(status, months) or 'none set'})"
        if status == "gold":  # e.g. a conference set to gold by hand, yet no licence found
            return None, None, None, (f"{why}; the venue's default is gold but no open licence "
                                      f"was found for this paper - check by hand")
        if status is None:
            return None, None, None, f"{why}; the venue has no policy and no default"
    bronze = bool(work and work.oa_status == "bronze")
    if status == "closed" and bronze:
        return "bronze", None, None, (
            f"{why}; {reason}; but free to read at the publisher now: enter the publisher's "
            f"free-after delay as the embargo (0 if free at once)")
    if status == "green" and bronze:
        reason += "; also free at the publisher (bronze), but your own copy does not depend on it"
    if status in EMBARGOED and months is None:
        reason += "; embargo unknown: fill it in"
    return status, months, None, f"{why}; {reason}"


def check(db: Database, http: Http, ids: list[str] | None = None) -> list[Row]:
    rows = []
    for pub in sorted(db.publications.values(), key=lambda p: p.id):
        if ids and pub.id not in ids:
            continue
        if not ids and (pub.type not in CHECKED_TYPES or pub.status != "published"):
            continue
        work = openalex_work(http, pub.ids.doi) if pub.ids.doi else None
        venue = find(db, pub)
        status, months, lic, why = suggest(pub, work, venue)
        cur = pub.oa
        cur_lic = (cur.license or "") if cur else ""
        if cur and cur.status == "gold" and status and status != "gold":
            why += "; kept gold as you set it (open access bought?)"
            fill_status, fill_months, fill_lic = "gold", None, cur_lic
        elif status:
            fill_status, fill_months, fill_lic = status, months, lic or cur_lic
        else:
            fill_status = cur.status if cur else ""
            fill_months = cur.embargo if cur else None
            fill_lic = cur_lic
        when = pub.date.published or pub.date.online
        pv = pub_venue(pub)
        pmc = pub.ids.pmcid or ("yes (OpenAlex)" if work and work.in_pmc else "")
        rows.append(Row(
            id=pub.id, year=str(when.year) if when else "",
            venue=venue.name if venue else (pv[1] if pv else ""),
            current=show(cur.status, cur.embargo) if cur else "",
            suggested=show(status, months), status=fill_status,
            embargo="" if fill_months is None else str(fill_months), license=fill_lic,
            why=why, pmc=pmc, openalex=(work.oa_status or "") if work else "",
            openalex_license=(work.license or "") if work else "",
            openalex_id=(work.id or "") if work else ""))
    return rows


# ---------------------------------------------------------------------------------------------
# report, review sheet, apply
# ---------------------------------------------------------------------------------------------

def report(rows: list[Row], path: Path) -> Path:
    lines = ["# Open-access check\n",
             "`Suggested` comes from OpenAlex (a CC licence on the publisher's version in a fully "
             "OA venue means gold) and otherwise from the venue's policy (green: the accepted "
             "manuscript may go on your website after the embargo). `Sheet` is what the review "
             "sheet holds now. Nothing is written until you run `acad oa-check --apply` with "
             "the sheet.\n"]
    for title, part in (("Sheet differs from the record", [r for r in rows if r.differs]),
                        ("Sheet agrees with the record", [r for r in rows if not r.differs])):
        lines += [f"\n## {title} ({len(part)})\n",
                  "| ID | Year | Venue | Current | Suggested | Sheet | PMC | OpenAlex | Why |",
                  "|---|---|---|---|---|---|---|---|---|"]
        lines += [f"| {r.id} | {r.year} | {r.venue} | {r.current or '-'} | "
                  f"{r.suggested or '?'} | {r.sheet or '?'} | {r.pmc} | {r.openalex or '-'} | "
                  f"{r.why} |" for r in part]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_sheet(rows: list[Row], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[x.name for x in fields(Row)])
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))
    return path


def read_sheet(path: Path) -> list[Row]:
    with path.open(newline="", encoding="utf-8-sig") as f:  # -sig: Excel adds a BOM
        out = []
        for i, raw in enumerate(csv.DictReader(f), start=2):
            raw = {k: (v or "").strip() for k, v in raw.items() if k}
            where = f"{path.name} line {i} ({raw.get('id', '?')})"
            status = raw.get("status", "").lower()
            embargo = raw.get("embargo", "")
            if status and status not in STATUSES:
                raise ValueError(f"{where}: status {status!r} is not one of "
                                 f"{', '.join(STATUSES)}")
            if embargo and not embargo.isdigit():
                raise ValueError(f"{where}: embargo {embargo!r} is not a number of months")
            if status in EMBARGOED and not embargo:
                raise ValueError(f"{where}: {status} needs an embargo in months (0 if none)")
            if status and status not in EMBARGOED and embargo:
                raise ValueError(f"{where}: embargo is only for green and bronze; leave it "
                                 f"blank for {status}")
            out.append(Row(**{x.name: raw.get(x.name, "") for x in fields(Row)}
                           | {"status": status, "embargo": str(int(embargo)) if embargo else ""}))
    return out


def apply(db: Database, rows: list[Row], today: dt.date | None = None) -> list[str]:
    """Write each row's status, embargo and license (blank removes them), with today's date as
    `checked`, keeping `web` and `link`; fill `ids.openalex` when empty. Rows without a status
    are skipped."""
    today = today or dt.date.today()
    checked = yaml_value("checked", PartialDate(today.year, today.month, today.day))
    written = []
    for r in rows:
        if not r.status:
            continue
        if r.id not in db.sources:
            raise ValueError(f"unknown ID in the sheet: {r.id}")
        path = db.sources[r.id]
        data = yamlio.load(path)
        oa = CommentedMap()
        oa.fa.set_flow_style()
        oa["status"] = r.status
        if r.embargo:
            oa["embargo"] = int(r.embargo)
        if r.license:
            oa["license"] = r.license
        oa["checked"] = checked
        old = data.get("oa") or {}
        for key in ("web", "link"):
            if old.get(key):
                oa[key] = old[key]
        OpenAccess.model_validate(_plain(oa))
        _insert(data, "oa", oa, FIELD_ORDER)
        if r.openalex_id:
            ids = data.get("ids")
            if ids is not None and not ids.get("openalex"):
                ids["openalex"] = r.openalex_id
        Publication.model_validate(_plain(data))  # never write a record that would not load
        yamlio.dump(data, path)
        written.append(r.id)
    return written
