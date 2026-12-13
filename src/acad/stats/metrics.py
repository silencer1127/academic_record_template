"""Citation snapshots from OpenAlex (`acad metrics`): data/metrics/openalex-YYYY-MM-DD.yaml.

A snapshot records, on the day you take it, each work's citation count and its counts by year,
and OpenAlex's own author profile (found by the ORCID in profile.yaml). Snapshots are kept, so
the reports can show how the numbers moved between two dates. Take one whenever you like,
e.g. before updating the CV. OpenAlex usually counts somewhat lower than Google Scholar.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from acad import yamlio
from acad.db import Database
from acad.enrich.http import Http
from acad.models.publication import Publication

API = "https://api.openalex.org"
BATCH = 40  # DOIs per request (OpenAlex allows up to 50 alternatives in one filter)
SELECT = "id,doi,cited_by_count,counts_by_year"


@dataclass
class WorkCount:
    openalex: str | None
    cited_by: int
    by_year: dict[int, int] = field(default_factory=dict)


@dataclass
class Snapshot:
    date: dt.date
    works: dict[str, WorkCount]  # record ID -> counts
    author: dict[str, Any] = field(default_factory=dict)  # OpenAlex's author profile
    not_found: list[str] = field(default_factory=list)
    path: Path | None = None


def counted(pub: Publication) -> bool:
    """Works we ask OpenAlex about: anything public with a DOI or an OpenAlex ID."""
    return not pub.is_manuscript and bool(pub.ids.doi or pub.ids.openalex)


def _short(openalex_url: str | None) -> str | None:
    return openalex_url.rsplit("/", 1)[-1] if openalex_url else None


def _work(body: dict[str, Any]) -> WorkCount:
    return WorkCount(_short(body.get("id")), int(body.get("cited_by_count") or 0),
                     {int(y["year"]): int(y["cited_by_count"])
                      for y in body.get("counts_by_year") or [] if y.get("cited_by_count")})


def fetch(db: Database, http: Http, today: dt.date | None = None,
          progress: Callable[[str], None] = lambda _: None) -> Snapshot:
    today = today or dt.date.today()
    email = http.require_email()
    pubs = [p for p in db.publications.values() if counted(p)]
    by_doi = {p.ids.doi.lower(): p.id for p in pubs if p.ids.doi}
    works: dict[str, WorkCount] = {}

    plain = [d for d in by_doi if not re.search(r"[|,]", d)]  # filter syntax uses | and ,
    for i in range(0, len(plain), BATCH):
        chunk = plain[i:i + BATCH]
        progress(f"works {i + 1}-{i + len(chunk)} of {len(by_doi)}")
        body = http.get("openalex", f"{API}/works",
                        {"filter": "doi:" + "|".join(chunk), "per-page": 50,
                         "select": SELECT, "mailto": email}) or {}
        for w in body.get("results") or []:
            doi = (w.get("doi") or "").lower().removeprefix("https://doi.org/")
            if doi in by_doi:
                works[by_doi[doi]] = _work(w)
    for doi in set(by_doi) - set(plain):  # rare DOIs with | or ,: one request each
        w = http.get("openalex", f"{API}/works/doi:{doi}", {"select": SELECT, "mailto": email})
        if w:
            works[by_doi[doi]] = _work(w)
    for p in pubs:  # no DOI, but an OpenAlex ID
        if p.id not in works and not p.ids.doi and p.ids.openalex:
            w = http.get("openalex", f"{API}/works/{p.ids.openalex}",
                         {"select": SELECT, "mailto": email})
            if w:
                works[p.id] = _work(w)

    author: dict[str, Any] = {}
    orcid = db.profile.orcid if db.profile else None
    if orcid:
        progress("author profile")
        a = http.get("openalex", f"{API}/authors/orcid:{orcid}", {"mailto": email})
        if a:
            stats = a.get("summary_stats") or {}
            author = {"openalex": _short(a.get("id")), "orcid": orcid,
                      "works": a.get("works_count"), "cited_by": a.get("cited_by_count"),
                      "h_index": stats.get("h_index"), "i10_index": stats.get("i10_index"),
                      "by_year": {int(y["year"]): int(y["cited_by_count"])
                                  for y in a.get("counts_by_year") or []}}
    # a preprint whose paper is out is usually merged into the paper's work by OpenAlex
    missing = sorted(p.id for p in pubs if p.id not in works
                     and not (p.type == "preprint" and db.is_followed(p)))
    return Snapshot(today, works, author, missing)


# ---------------------------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------------------------

def _flow(d: dict) -> Any:
    from ruamel.yaml.comments import CommentedMap

    m = CommentedMap(d)
    m.fa.set_flow_style()
    return m


def save(snap: Snapshot, folder: Path) -> Path:
    from ruamel.yaml.comments import CommentedMap

    folder.mkdir(parents=True, exist_ok=True)
    data = CommentedMap()
    data["date"] = snap.date.isoformat()
    data["source"] = "OpenAlex"
    if snap.author:
        author = CommentedMap({k: v for k, v in snap.author.items() if k != "by_year"})
        author["by_year"] = _flow(dict(sorted(snap.author.get("by_year", {}).items())))
        data["author"] = author
    works = CommentedMap()
    for rid in sorted(snap.works):
        w = snap.works[rid]
        works[rid] = _flow({"openalex": w.openalex, "cited_by": w.cited_by,
                            "by_year": _flow(dict(sorted(w.by_year.items())))})
    data["works"] = works
    if snap.not_found:
        data["not_found"] = snap.not_found
    path = folder / f"openalex-{snap.date.isoformat()}.yaml"
    path.write_text("# Citation counts from OpenAlex (`acad metrics`). Generated; do not edit.\n"
                    + yamlio.dumps(data), encoding="utf-8")
    return path


def load(path: Path) -> Snapshot:
    data = yamlio.load(path)
    works = {rid: WorkCount(w.get("openalex"), int(w.get("cited_by") or 0),
                            {int(y): int(n) for y, n in (w.get("by_year") or {}).items()})
             for rid, w in (data.get("works") or {}).items()}
    author = dict(data.get("author") or {})
    if "by_year" in author:
        author["by_year"] = {int(y): int(n) for y, n in author["by_year"].items()}
    return Snapshot(dt.date.fromisoformat(str(data["date"])), works, author,
                    list(data.get("not_found") or []), path)


def snapshots(folder: Path) -> list[Snapshot]:
    """All snapshots, oldest first."""
    return [load(p) for p in sorted(folder.glob("openalex-*.yaml"))]
