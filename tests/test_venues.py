import json
import shutil
from pathlib import Path

import httpx
import pytest

from acad.db import Database
from acad.enrich.http import Http
from acad.enrich.policy import business_model, parse_page, suggest_oa
from acad.models.venue import Policy, PolicyOption
from acad.paths import Paths
from acad.validate import validate
from acad.venues import append, fetch, key, missing, new_entries, policy_changes, series

SAMPLE = Path(__file__).parent / "fixtures" / "sample"


def option(embargo="No embargo", fee=False, locations=("Author's Homepage",), funders=()):
    def item(label, data, kind="list"):
        return {"label": label, "data": list(data), "type": kind}
    return {"monicker": "x", "detail": [
        item("Prerequisites", [None]),
        item("Prerequisite Funders", [{"id": 1, "label": f, "value": "/f/1"} for f in funders],
             "urls"),
        item("OA Fee", ["This option has an Open Access fee"] if fee else [None]),
        item("Embargo", [embargo]),
        item("Licence", ["CC BY-NC-ND"]),
        item("Copyright Owner", ["$undefined"]),
        item("Locations", locations),
        item("Conditions", ["Must link to publisher version with DOI"]),
        item("Notes", []),
    ]}


def page(accepted, published, submitted=()):
    payload = (json.dumps({"accepted": accepted, "published": published,
                           "submitted": list(submitted)})
               + ' ... "title":"Journal of Tests","issn":"1234-5678","eissn":"8765-4321",'
               '"combinedId":"1234-5678-8765-4321","publisher":"Test Press","note":""')
    half = len(payload) // 2  # the data is split over several script chunks
    return "".join(f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>"
                   for part in (payload[:half], payload[half:]))


def test_series_and_key():
    assert series("IEEE 17th International Symposium on Biomedical Imaging") == \
        "IEEE International Symposium on Biomedical Imaging"
    assert series("Proc. SPIE Medical Imaging 2019: Image Processing") == \
        "Proc. SPIE Medical Imaging: Image Processing"
    assert key("The Example Journal") == key("Example Journal")
    assert key("Epilepsy & Behavior") == key("Epilepsy and Behavior")


def test_parse_page():
    p = parse_page(page([option(), option("24 months", locations=["Institutional Repository"],
                                          funders=["UKRI"])], [option(fee=True)]))
    assert (p.title, p.publisher, p.issn) == ("Journal of Tests", "Test Press",
                                              ["1234-5678", "8765-4321"])
    first, second = p.policy.accepted
    assert first.embargo_months == 0 and first.locations == ["Author's Homepage"]
    assert second.embargo_months == 24 and second.prerequisites == ["UKRI"]
    assert p.policy.published[0].fee


def test_parse_page_follows_references():
    # React sends a repeated block as a reference to its first copy
    ref = {"monicker": "x", "detail": "$22:props:children:0:props:accepted:0:detail"}
    p = parse_page(page([option()], [option(fee=True)], [ref]))
    assert p.policy.submitted[0].locations == ["Author's Homepage"]


def test_suggestions():
    green = Policy(accepted=[PolicyOption(embargo_months=0, locations=["Author's Homepage"])],
                   published=[PolicyOption(fee=True)])
    late = Policy(accepted=[PolicyOption(embargo_months=12, locations=["Any Website"])])
    funder = Policy(accepted=[PolicyOption(embargo_months=0, locations=["Any Website"],
                                           prerequisites=["UKRI"])])
    assert business_model(None, green) == "hybrid"
    assert business_model(None, late) == "subscription"
    assert suggest_oa("hybrid", green)[0] == "green"
    assert suggest_oa("hybrid", green)[:2] == ("green", 0)
    assert suggest_oa("subscription", late) == ("green", 12, "accepted version on any website "
                                                "after 12 months")
    assert suggest_oa("subscription", funder)[:2] == ("closed", None)  # a funder route only
    assert suggest_oa("gold", None)[0] == "gold"
    s2o = Policy(published=[PolicyOption(embargo_months=0, licenses=["CC BY 4.0"])])
    assert business_model(None, s2o) == "diamond"
    assert suggest_oa("diamond", s2o)[0] == "gold"
    assert suggest_oa(None, None) == (None, None, "no policy yet")


def test_policy_changes():
    old = Policy(accepted=[PolicyOption(embargo_months=12, locations=["Any Website"])],
                 published=[PolicyOption(fee=True, licenses=["CC BY"])])
    new = Policy(accepted=[PolicyOption(embargo_months=6, locations=["Any Website"])],
                 published=[PolicyOption(fee=True, licenses=["CC BY"])])
    assert policy_changes(old, new) == [
        "accepted version: no longer 12 months · Any Website; now 6 months · Any Website"]
    assert policy_changes(old, old) == [] and policy_changes(None, new) == []


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    shutil.copytree(SAMPLE, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv("ACAD_CONTACT_EMAIL", "test@example.org")
    return tmp_path


def test_sync_then_fetch(repo):
    db = Database.load(Paths(repo))
    entries = new_entries(db, {"Doe_SalienceNetwork": ["1111-2222"]})
    assert entries and all(e["kind"] in ("journal", "conference") for e in entries)
    append(db, entries)
    db = Database.load(Paths(repo))
    assert missing(db) == {}
    assert not [i for i in validate(db) if "venues.yaml" in i.message]

    # point the first venue at a policy page; OpenAlex says it is not an OA journal
    path = repo / "data" / "venues.yaml"
    text = path.read_text().replace(f"  - name: {entries[0]['name']}\n",
                                    f"  - name: {entries[0]['name']}\n"
                                    "    policy_url: https://opf.test/publication/1\n", 1)
    path.write_text(text)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "opf.test":
            return httpx.Response(200, text=page([option()], [option(fee=True)]))
        return httpx.Response(200, json={"display_name": "J", "is_oa": False,
                                         "is_in_doaj": False, "apc_usd": 3000})

    http = Http(repo, transport=httpx.MockTransport(handler))
    rows = fetch(Database.load(Paths(repo)), http)
    first = rows[0]
    assert (first.model, first.oa_default, first.embargo_default) == ("hybrid", "green", 0)
    assert first.changes == []  # a first fetch is not a change
    opf = next(r for r in seen if r.url.host == "opf.test")
    assert "test@example.org" not in opf.headers["user-agent"]  # no email to scraped pages
    db = Database.load(Paths(repo))
    venue = db.section("venues.yaml")[0]
    assert venue.policy.checked is not None and "8765-4321" in venue.issn
    assert not [i for i in validate(db) if i.level == "error"]

    # a hand-set default is never overwritten; the difference is reported
    path.write_text(path.read_text().replace("oa_default: green", "oa_default: closed", 1))
    rows = fetch(Database.load(Paths(repo)), http)
    assert rows[0].oa_default == "closed"
    assert any("policy suggests green" in m for m in rows[0].messages)

    # the publisher adds a 6-month embargo: reported, and the hand-set default is kept
    path.write_text(path.read_text().replace("oa_default: closed", "oa_default: green", 1))
    pages = iter([page([option(embargo="6 months")], [option(fee=True)])])

    def later(request: httpx.Request) -> httpx.Response:
        if request.url.host == "opf.test":
            return httpx.Response(200, text=next(pages))
        return handler(request)

    rows = fetch(Database.load(Paths(repo)), Http(repo, refresh=True,
                                                  transport=httpx.MockTransport(later)))
    assert rows[0].changes == ["accepted version: no longer no embargo · Author's Homepage · "
                               "CC BY-NC-ND; now 6 months · Author's Homepage · CC BY-NC-ND"]
    assert rows[0].embargo_default == 0
    assert any("policy suggests 6 months, kept 0" in m for m in rows[0].messages)
