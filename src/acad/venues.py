"""Which venue (data/venues.yaml) a publication belongs to, and `acad venues sync`.

Journals match by name; conferences by series: '22nd International Conference on Medical
Image Computing ...' and 'Proc. SPIE Medical Imaging 2019: Image Processing' lose their number
and year. Other spellings go in a venue's `names` list.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from unidecode import unidecode

from acad import yamlio
from acad.db import Database
from acad.enrich.enrich import _insert, _plain, yaml_value
from acad.enrich.http import Http
from acad.models.common import PartialDate
from acad.models.publication import Publication
from acad.models.venue import VenueInfo

VENUES_FILE = "venues.yaml"
_ORDINAL = re.compile(r"\b\d+(?:st|nd|rd|th)\s+", re.IGNORECASE)
_YEAR = re.compile(r"\s*\b(?:19|20)\d{2}\b")


def series(name: str) -> str:
    """Display name without the meeting number and year."""
    s = _YEAR.sub("", _ORDINAL.sub("", name))
    s = re.sub(r"\s+([:,])", r"\1", s)
    return re.sub(r"\s+", " ", s).strip(" ,:")


def key(name: str) -> str:
    """Matching key: series name, ASCII, lower case, no 'the', letters and digits only."""
    s = unidecode(series(name)).lower()
    s = re.sub(r"^the\s+", "", s)
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]", "", s)


def pub_venue(pub: Publication) -> tuple[str, str] | None:
    """(kind, name as written) for journal articles and conference papers, else None."""
    if pub.type == "journal_article" and pub.journal:
        return "journal", pub.journal.name
    if pub.type == "conference_paper":
        v = pub.proceedings or pub.event
        if v:
            return "conference", v.name
    return None


def venues(db: Database) -> list[VenueInfo]:
    return db.section(VENUES_FILE)


def index(items: list[VenueInfo]) -> dict[str, VenueInfo]:
    out: dict[str, VenueInfo] = {}
    for v in items:
        for name in (v.name, *v.names):
            out.setdefault(key(name), v)
    return out


def find(db: Database, pub: Publication) -> VenueInfo | None:
    pv = pub_venue(pub)
    return index(venues(db)).get(key(pv[1])) if pv else None


def missing(db: Database) -> dict[str, list[Publication]]:
    """Venue key -> the publications whose venue isn't in venues.yaml yet."""
    known = index(venues(db))
    out: dict[str, list[Publication]] = {}
    for pub in db.publications.values():
        pv = pub_venue(pub)
        if pv and key(pv[1]) not in known:
            out.setdefault(key(pv[1]), []).append(pub)
    return out


def new_entries(db: Database, issns: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """Entries for every venue used in the records but absent from venues.yaml. `issns` maps a
    publication id to the ISSNs Crossref gives for it."""
    issns = issns or {}
    out = []
    for pubs in missing(db).values():
        pubs.sort(key=lambda p: (p.date.published or p.date.online).key
                  if (p.date.published or p.date.online) else (0, 0, 0))
        kind, name = pub_venue(pubs[-1])  # type: ignore[misc]
        entry: dict[str, Any] = {"name": series(name) if kind == "conference" else name,
                                 "kind": kind}
        spellings = sorted({pub_venue(p)[1] for p in pubs} - {entry["name"]})  # type: ignore
        if kind == "journal" and spellings:
            entry["names"] = spellings
        publishers = Counter(p.publisher for p in pubs if p.publisher)
        if publishers:
            entry["publisher"] = publishers.most_common(1)[0][0]
        found = [i for p in pubs for i in issns.get(p.id, [])]
        if found:
            entry["issn"] = list(dict.fromkeys(found))
        out.append(entry)
    return sorted(out, key=lambda e: (e["kind"] != "journal", e["name"].lower()))


def to_yaml(value: Any, depth: int = 0) -> Any:
    """Plain data -> ruamel nodes: short lists of scalars in flow style, the rest in block."""
    if isinstance(value, dict):
        m = CommentedMap()
        for k, v in value.items():
            m[k] = to_yaml(v, depth + 1)
        return m
    if isinstance(value, list):
        seq = CommentedSeq(to_yaml(v, depth + 1) for v in value)
        scalars = all(not isinstance(v, (dict, list)) for v in value)
        if scalars and sum(len(str(v)) + 2 for v in value) <= 60:
            seq.fa.set_flow_style()  # short lists on one line, long ones one item per line
        return seq
    return value


def append(db: Database, entries: list[dict[str, Any]]) -> None:
    path = db.paths.data / VENUES_FILE
    data = yamlio.load(path) if path.exists() else None
    if data is None:
        data = CommentedSeq()
    for e in entries:
        VenueInfo.model_validate(e)
        data.append(to_yaml(e))
    yamlio.dump(data, path)


# ---------------------------------------------------------------------------------------------
# acad venues fetch
# ---------------------------------------------------------------------------------------------

@dataclass
class Fetched:
    name: str
    kind: str
    policy_url: str | None
    issn: list[str]
    model: str | None
    oa_default: str | None
    why: str
    messages: list[str] = field(default_factory=list)
    embargo_default: int | None = None
    changes: list[str] = field(default_factory=list)  # policy routes since the last check


def _route(o: Any) -> str:
    parts = ["no embargo" if not o.embargo_months else f"{o.embargo_months} months"]
    if o.fee:
        parts.append("fee")
    parts += o.locations + o.licenses
    if o.prerequisites:
        parts.append("requires " + ", ".join(o.prerequisites))
    return " · ".join(parts)


def policy_changes(old: Any, new: Any) -> list[str]:
    """What changed between two stored policies, version by version (empty when either is
    missing: a first fetch is not a change)."""
    if old is None or new is None:
        return []
    out = []
    for version in ("submitted", "accepted", "published"):
        a = {_route(o) for o in getattr(old, version)}
        b = {_route(o) for o in getattr(new, version)}
        if a == b:
            continue
        gone, added = sorted(a - b), sorted(b - a)
        text = f"{version} version:"
        if gone:
            text += " no longer " + "; ".join(gone)
        if added:
            text += (";" if gone else "") + " now " + "; ".join(added)
        out.append(text)
    return out


def fetch(db: Database, http: Http, names: list[str] | None = None,
          today: dt.date | None = None) -> list[Fetched]:
    """Refresh each venue's policy (Open Policy Finder, when `policy_url` is set) and business
    model (OpenAlex, by ISSN). `policy` is replaced and what changed since the last check is
    reported; publisher, issn, model, oa_default and embargo_default are only filled when empty,
    and a differing answer is reported instead. Papers are never touched: their `oa` is yours."""
    from acad.enrich.policy import business_model, fetch_page, openalex_source, suggest_oa

    today = today or dt.date.today()
    path = db.paths.data / VENUES_FILE
    data = yamlio.load(path) if path.exists() else None
    out: list[Fetched] = []
    order = list(VenueInfo.model_fields)
    for node in data or []:
        venue = VenueInfo.model_validate(_plain(node))
        if names and venue.name not in names:
            continue
        msgs: list[str] = []
        page = fetch_page(http, venue.policy_url) if venue.policy_url else None
        if venue.policy_url and page is None:
            msgs.append("policy page could not be read")
        policy = venue.policy
        changes: list[str] = []
        if page is not None:
            day = http.fetched or today  # the day the page was read, not the cache's re-read
            policy = page.policy.model_copy(update={"checked": PartialDate(
                day.year, day.month, day.day)})
            changes = policy_changes(venue.policy, policy)
            dumped = policy.model_dump(exclude_defaults=True)
            dumped["checked"] = yaml_value("checked", policy.checked)
            _insert(node, "policy", to_yaml(dumped), order)
            if page.publisher and not venue.publisher:
                _insert(node, "publisher", page.publisher, order)
            issns = list(dict.fromkeys([*venue.issn, *page.issn]))
            if issns != venue.issn:
                _insert(node, "issn", to_yaml(issns), order)
        issns = list(node.get("issn") or [])
        source = openalex_source(http, issns) if issns else None
        model = business_model(source, policy)
        if model and venue.model is None:
            _insert(node, "model", model, order)
        elif model and model != venue.model:
            msgs.append(f"model: sources suggest {model}, kept {venue.model}")
        suggestion, months, why = suggest_oa(node.get("model"), policy)
        if suggestion is None and venue.oa_default:
            why = "set by hand"
        if suggestion and venue.oa_default is None:
            _insert(node, "oa_default", suggestion, order)
        elif suggestion and suggestion != venue.oa_default:
            msgs.append(f"oa_default: policy suggests {suggestion} ({why}), kept "
                        f"{venue.oa_default}")
        if node.get("oa_default") == "green" and months is not None and suggestion == "green":
            if venue.embargo_default is None:
                _insert(node, "embargo_default", months, order)
            elif venue.embargo_default != months:
                msgs.append(f"embargo_default: policy suggests {months} months, kept "
                            f"{venue.embargo_default}")
        if node.get("oa_default") == "green" and node.get("embargo_default") is None:
            msgs.append("oa_default is green but embargo_default is not set: add it by hand")
        VenueInfo.model_validate(_plain(node))
        out.append(Fetched(venue.name, venue.kind, venue.policy_url, issns, node.get("model"),
                           node.get("oa_default"), why, msgs, node.get("embargo_default"),
                           changes))
    if data is not None:
        yamlio.dump(data, path)
    return out


def report(rows: list[Fetched], path: Path) -> Path:
    lines = ["# Venues\n",
             "`model`, `oa_default` and `embargo_default` are filled only when empty; edit them "
             "in data/venues.yaml when you know better. They only pre-fill a paper added later "
             "(`acad add doi`): each paper's own `oa` is what counts, and nothing here changes "
             "it.\n",
             "| Venue | Model | Default | Embargo | Why | Policy |", "|---|---|---|---|---|---|"]
    for r in rows:
        policy = f"[page]({r.policy_url})" if r.policy_url else "no policy_url"
        months = "" if r.embargo_default is None else f"{r.embargo_default} mo"
        lines.append(f"| {r.name} | {r.model or '?'} | {r.oa_default or '?'} | {months} | "
                     f"{r.why} | {policy} |")
    changed = [(r.name, c) for r in rows for c in r.changes]
    if changed:
        lines += ["\n## Policy changed since the last check\n",
                  "Defaults you set are kept (a differing suggestion is listed below); existing "
                  "papers keep their `oa`. Look at the page if a change matters to a paper.\n"]
        lines += [f"- {n}: {c}" for n, c in changed]
    todo = [r for r in rows if not r.policy_url and not r.oa_default]
    if todo:
        lines += ["\n## No policy_url yet\n",
                  "Search https://openpolicyfinder.jisc.ac.uk by title or ISSN and put the "
                  "publication page URL in `policy_url`, then run `acad venues fetch` again.\n"]
        lines += [f"- {r.name} ({r.kind}{', ISSN ' + ', '.join(r.issn) if r.issn else ''})"
                  for r in todo]
    notes = [(r.name, m) for r in rows for m in r.messages]
    if notes:
        lines += ["\n## Differences (not written)\n"] + [f"- {n}: {m}" for n, m in notes]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
