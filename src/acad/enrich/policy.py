"""Open-access policy of a venue: Open Policy Finder pages (posting rules) and OpenAlex sources
(whether the journal is fully open access).

Open Policy Finder has no open API, so `policy_url` pages are read as HTML. The page is a
Next.js app: its data sits in `self.__next_f.push([1, "..."])` script chunks; joined and
unescaped, they contain a JSON object {"accepted": [...], "published": [...], "submitted": [...]}
and the journal details (title, ISSN, eISSN, publisher).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from acad.enrich.http import Http
from acad.models.venue import Policy, PolicyOption

OPENALEX = "https://api.openalex.org/sources/issn:"
WEBSITES = ("Author's Homepage", "Any Website", "Non-Commercial Website")

_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')


@dataclass
class PolicyPage:
    title: str | None = None
    publisher: str | None = None
    issn: list[str] = field(default_factory=list)
    policy: Policy = field(default_factory=Policy)


@dataclass
class Source:
    """OpenAlex's view of a journal."""

    name: str | None = None
    is_oa: bool = False
    in_doaj: bool = False
    apc_usd: int | None = None


def _payload(html: str) -> str:
    return "".join(json.loads(f'"{m}"') for m in _CHUNK.findall(html))


def _values(item: dict[str, Any]) -> list[str]:
    out = []
    for v in item.get("data") or []:
        if isinstance(v, dict):
            v = v.get("label")
        if isinstance(v, str) and v and v != "$undefined":
            out.append(v.strip())
    return out


def _months(text: str) -> int | None:
    if not text:
        return None
    if text.lower().startswith("no embargo"):
        return 0
    m = re.match(r"(\d+)\s*(month|year)", text.lower())
    if not m:
        return None
    return int(m.group(1)) * (12 if m.group(2) == "year" else 1)


def _resolve(value: Any, root: dict[str, Any]) -> Any:
    """React sends a repeated value as a reference to its first copy, e.g.
    "$22:props:children:...:accepted:0:detail". The tail after 'submitted', 'accepted' or
    'published' is a path inside the same policy object, so follow that."""
    if not (isinstance(value, str) and value.startswith("$") and ":" in value):
        return value
    parts = value.split(":")
    starts = [i for i, p in enumerate(parts) if p in ("submitted", "accepted", "published")]
    if not starts:
        return None
    node: Any = root
    for part in parts[starts[-1]:]:
        try:
            node = node[int(part)] if isinstance(node, list) else node[part]
        except (KeyError, IndexError, ValueError, TypeError):
            return None
        node = _resolve(node, root)
    return node


def _option(raw: dict[str, Any]) -> PolicyOption:
    d = {item.get("label"): _values(item) for item in raw.get("detail", [])}
    embargo = d.get("Embargo") or [""]
    return PolicyOption(
        embargo_months=_months(embargo[0]),
        fee=bool(d.get("OA Fee")),
        licenses=d.get("Licence", []),
        locations=d.get("Locations", []),
        conditions=d.get("Conditions", []),
        prerequisites=[*d.get("Prerequisites", []), *d.get("Prerequisite Funders", []),
                       *d.get("Prerequisite Subjects", [])],
        notes=d.get("Notes", []),
    )


def _expand(option: Any, root: dict[str, Any]) -> dict[str, Any]:
    option = _resolve(option, root)
    if not isinstance(option, dict):
        return {}
    detail = _resolve(option.get("detail"), root) or []
    return {**option, "detail": [d for d in (_resolve(x, root) for x in detail)
                                 if isinstance(d, dict)]}


def parse_page(html: str) -> PolicyPage | None:
    """The policy and journal details from an Open Policy Finder publication page."""
    s = _payload(html)
    decoder = json.JSONDecoder()
    start = s.find('{"accepted":')
    if start < 0:
        return None
    raw, _ = decoder.raw_decode(s, start)
    page = PolicyPage(policy=Policy(**{
        version: [_option(_expand(o, raw)) for o in _resolve(raw.get(version), raw) or []]
        for version in ("submitted", "accepted", "published")}))
    m = re.search(r'"title":("(?:[^"\\]|\\.)*"),"issn":("[^"]*"|null),"eissn":("[^"]*"|null)'
                  r'(?:,"combinedId":"[^"]*")?(?:,"publisher":("(?:[^"\\]|\\.)*"))?', s)
    if m:
        title, issn, eissn, publisher = (json.loads(g) if g else None for g in m.groups())
        page.title, page.publisher = title or None, publisher or None
        page.issn = [i for i in (issn, eissn) if i]
    return page


def fetch_page(http: Http, url: str) -> PolicyPage | None:
    html = http.get("openpolicyfinder", url, as_text=True, anonymous=True, pace=2.0)
    return parse_page(html) if html else None


def openalex_source(http: Http, issns: list[str]) -> Source | None:
    for issn in issns:
        body = http.get("openalex", OPENALEX + issn, {"mailto": http.require_email()}, pace=0.2)
        if body:
            return Source(name=body.get("display_name"), is_oa=bool(body.get("is_oa")),
                          in_doaj=bool(body.get("is_in_doaj")), apc_usd=body.get("apc_usd"))
    return None


def business_model(source: Source | None, policy: Policy | None) -> str | None:
    """diamond / gold (fully OA) from OpenAlex; hybrid / subscription from the policy."""
    if source and (source.is_oa or source.in_doaj):
        return "diamond" if source.apc_usd == 0 else "gold"
    if policy is None or not (policy.published or policy.accepted):
        return None
    if policy.published and all(_free(o) for o in policy.published):
        return "diamond"  # e.g. Subscribe to Open: every paper free under a CC licence
    return "hybrid" if any(o.fee for o in policy.published) else "subscription"


def _free(o: PolicyOption) -> bool:
    return not o.fee and o.embargo_months == 0 and not o.prerequisites and \
        any(lic.upper().startswith("CC") for lic in o.licenses)


def suggest_oa(model: str | None, policy: Policy | None) -> tuple[str | None, int | None, str]:
    """(gold / green / closed, embargo in months, why) for a new paper whose authors don't buy
    OA. Green means the accepted manuscript may go on your homepage (a website route without a
    fee or a funder prerequisite); the embargo is that route's, the shortest if several."""
    if model in ("gold", "diamond"):
        return "gold", None, f"fully open-access journal ({model})"
    if policy is None or not (policy.accepted or policy.published):
        return None, None, "no policy yet"
    routes = [o for o in policy.accepted if not o.prerequisites and not o.fee
              and any(loc in WEBSITES for loc in o.locations)]
    if routes:
        best = min(routes, key=lambda o: o.embargo_months or 0)
        months = best.embargo_months or 0
        site = next(loc for loc in best.locations if loc in WEBSITES).lower()
        when = "without embargo" if months == 0 else f"after {months} months"
        return "green", months, f"accepted version on {site} {when}"
    if not policy.accepted:
        return "closed", None, "no route listed for the accepted version"
    return "closed", None, "no posting of the accepted version on your own website"
