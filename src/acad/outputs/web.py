"""Website data: build/web/publications.json, and `acad sync-web`.

Records on the website: journal articles and conference papers that are published, accepted or
in press; posted preprints; published theses. Never abstracts, manuscripts or on-hold items.
Every field is chosen here explicitly, so private fields (`notes`, grant costs, ...) cannot leak;
a test checks it. The PDF icon comes from build/web/pdfs.json (`acad build pdfs`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from acad.cite import author_name, cite
from acad.db import Database
from acad.models.common import PartialDate
from acad.models.publication import Publication
from acad.outputs.bibtex import entry
from acad.writers import html_runs, plain

SCHEMA_VERSION = 1  # bump when the JSON layout changes in a way the website must follow
PAPER_TYPES = ("journal_article", "conference_paper")


def on_website(pub: Publication) -> bool:
    if pub.type in PAPER_TYPES:
        return pub.status in ("published", "accepted", "in_press")
    if pub.type == "preprint":
        return pub.status == "posted"
    if pub.type == "thesis":
        return pub.status == "published"
    return False


def _iso(d: PartialDate | None) -> str | None:
    return d.iso() if d else None


def _drop_empty(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, [], {}, "")}


def venue(pub: Publication) -> dict[str, Any] | None:
    for kind, v in (("journal", pub.journal), ("proceedings", pub.proceedings),
                    ("server", pub.server)):
        if v:
            return _drop_empty({"kind": kind, "name": v.name, "abbrev": v.abbrev})
    if pub.event:
        return _drop_empty({"kind": "event", "name": pub.event.name,
                            "abbrev": pub.event.abbrev})
    if pub.thesis:
        return {"kind": "school", "name": pub.thesis.school}
    return None


def links(pub: Publication, pdf: dict[str, Any] | None) -> dict[str, Any]:
    ids = pub.ids
    out = {
        "doi": f"https://doi.org/{ids.doi}" if ids.doi else None,
        "pubmed": f"https://pubmed.ncbi.nlm.nih.gov/{ids.pmid}/" if ids.pmid else None,
        "pmc": f"https://pmc.ncbi.nlm.nih.gov/articles/{ids.pmcid}/" if ids.pmcid else None,
        "arxiv": f"https://arxiv.org/abs/{ids.arxiv}" if ids.arxiv else None,
        "url": pub.links.url,
        "code": pub.links.code,
        "video": pub.links.video,
        "slides": pub.links.slides,
        "data": pub.links.data,
    }
    if pdf:  # what the PDF icon opens: our copy (relative to the web folder) or a link
        out["pdf"] = pdf.get("file") or pdf.get("url")
    return _drop_empty(out)


def record(db: Database, pub: Publication, pdf: dict[str, Any] | None,
           shown: set[str], follows: dict[str, list[str]]) -> dict[str, Any]:
    c = cite(pub, db.is_me)
    authors = [_drop_empty({
        "name": a.name,
        "short": author_name(a),
        "me": db.is_me(a) or None,
        "mentee": a.mentee or None,
        "equal": a.equal,
        "group": a.group or None,
    }) for a in pub.authors]
    commentaries = [_drop_empty({
        "kind": cc.kind,
        "citation_html": html_runs(child.runs),
        "citation_text": plain(child.runs),
        "url": child.link,
    }) for cc, child in zip(pub.commentaries, c.children, strict=False)]
    ev = pub.event
    out = {
        "id": pub.id,
        "type": pub.type,
        "genre": pub.genre,
        "status": pub.status,
        "peer_reviewed": pub.is_peer_reviewed,
        "title": pub.title,
        "authors": authors,
        "venue": venue(pub),
        "event": _drop_empty({"name": ev.name, "city": ev.city, "region": ev.region,
                              "country": ev.country, "start": _iso(ev.start),
                              "end": _iso(ev.end)}) if ev else None,
        "volume": pub.volume,
        "issue": pub.issue,
        "pages": pub.pages,
        "article_number": pub.article_number,
        "year": pub.year,
        "date": _drop_empty({"published": _iso(pub.date.published),
                             "online": _iso(pub.date.online),
                             "accepted": _iso(pub.date.accepted)}),
        "ids": _drop_empty({"doi": pub.ids.doi, "pmid": pub.ids.pmid, "pmcid": pub.ids.pmcid,
                            "arxiv": pub.ids.arxiv}),
        "links": links(pub, pdf),
        "pdf": _drop_empty({"file": pdf.get("file"), "url": pdf.get("url"),
                            "source": pdf.get("source")}) if pdf else None,
        "oa": _drop_empty({"status": pub.oa.status, "license": pub.oa.license})
        if pub.oa else None,
        "abstract": pub.abstract,
        "keywords": pub.keywords,
        "awards": pub.awards,
        "commentaries": commentaries,
        # the later paper this preprint / conference paper became, and the reverse
        "followed_by": [f for f in pub.followed_by if f in shown],
        "follows": follows.get(pub.id, []),
        "citation": {"html": html_runs(c.runs), "text": plain(c.runs)},
        "bibtex": entry(pub, "web"),
    }
    return _drop_empty(out)


@dataclass
class WebResult:
    path: Path
    count: int
    by_type: dict[str, int]
    pdfs_missing: bool  # build/web/pdfs.json absent: no PDF icons
    pdfs_generated: str | None = None


def build(db: Database, out: Path, today: dt.date | None = None) -> WebResult:
    today = today or dt.date.today()
    pubs = sorted((p for p in db.publications.values() if on_website(p)),
                  key=lambda p: p.sort_key(), reverse=True)
    shown = {p.id for p in pubs}
    follows: dict[str, list[str]] = {}
    for p in pubs:
        for f in p.followed_by:
            if f in shown:
                follows.setdefault(f, []).append(p.id)
    manifest_path = out / "pdfs.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) \
        if manifest_path.is_file() else {}
    pdfs = manifest.get("papers", {})
    records = [record(db, p, pdfs.get(p.id), shown, follows) for p in pubs]
    by_type: dict[str, int] = {}
    for p in pubs:
        by_type[p.type] = by_type.get(p.type, 0) + 1
    out.mkdir(parents=True, exist_ok=True)
    path = out / "publications.json"
    path.write_text(json.dumps({"schema": SCHEMA_VERSION, "generated": today.isoformat(),
                                "count": len(records), "publications": records},
                               indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return WebResult(path, len(records), by_type, not manifest_path.is_file(),
                     manifest.get("generated"))


# ---------------------------------------------------------------------------------------------
# sync-web: copy the build into the website repository
# ---------------------------------------------------------------------------------------------

@dataclass
class SyncPlan:
    copy: list[tuple[Path, Path]] = field(default_factory=list)
    remove: list[Path] = field(default_factory=list)
    same: int = 0


def _digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sync_plan(src: Path, dest: Path, pdf_dest: Path) -> SyncPlan:
    """What `sync-web` would do: copy publications.json and the hosted PDFs that are new or
    changed; remove PDFs in the website's PDF folder that are no longer hosted."""
    plan = SyncPlan()
    pairs = [(src / "publications.json", dest / "publications.json")]
    hosted = sorted((src / "pdfs").glob("*.pdf"))
    pairs += [(f, pdf_dest / f.name) for f in hosted]
    for a, b in pairs:
        if b.is_file() and b.stat().st_size == a.stat().st_size and _digest(a) == _digest(b):
            plan.same += 1
        else:
            plan.copy.append((a, b))
    names = {f.name for f in hosted}
    if pdf_dest.is_dir():
        plan.remove = sorted(f for f in pdf_dest.glob("*.pdf") if f.name not in names)
    return plan


def sync_apply(plan: SyncPlan) -> None:
    for a, b in plan.copy:
        b.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(a, b)
    for f in plan.remove:
        f.unlink()
