import csv
import datetime as dt
import shutil
from pathlib import Path

import httpx
import pytest

from acad import yamlio
from acad.db import Database
from acad.enrich.http import Http
from acad.enrich.oa import apply, check, read_sheet, write_sheet
from acad.paths import Paths
from acad.validate import validate
from acad.venues import append, new_entries

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
WORKS = {
    # NeuroImage paper: CC licence on the publisher's version -> gold
    "10.5555/ni.2021.118758": {
        "id": "https://openalex.org/W111", "open_access": {"oa_status": "gold"},
        "primary_location": {"license": "cc-by"},
        "locations": [{"source": {"display_name": "PubMed Central"}}]},
    # Human Brain Mapping paper: free to read, no licence -> falls back to the venue
    "10.5555/hbm.70352": {
        "id": "https://openalex.org/W222", "open_access": {"oa_status": "bronze"},
        "primary_location": {"license": None}, "locations": []},
}


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    shutil.copytree(SAMPLE, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv("ACAD_CONTACT_EMAIL", "test@example.org")
    append(Database.load(Paths(tmp_path)), new_entries(Database.load(Paths(tmp_path))))
    path = tmp_path / "data" / "venues.yaml"
    path.write_text(path.read_text()
                    .replace("  - name: Human Brain Mapping\n",
                             "  - name: Human Brain Mapping\n    oa_default: green\n"
                             "    embargo_default: 12\n")
                    .replace("  - name: NeuroImage\n", "  - name: NeuroImage\n    model: gold\n"))
    return tmp_path


def http(repo: Path, seen: list) -> Http:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        doi = request.url.path.split("doi:", 1)[1]
        body = WORKS.get(doi)
        return httpx.Response(200, json=body) if body else httpx.Response(404)
    return Http(repo, transport=httpx.MockTransport(handler))


def edit(sheet: Path, rid: str, **values: str) -> None:
    """Change one row of the review sheet, as you would in a spreadsheet."""
    with sheet.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r["id"] == rid:
            r.update(values)
    with sheet.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def test_check_sheet_apply(repo):
    seen: list = []
    db = Database.load(Paths(repo))
    rows = {r.id: r for r in check(db, http(repo, seen))}
    assert set(rows) == {"Doe_SalienceNetwork", "Moreau_AttentionHubs"}  # published papers
    assert all(r.url.params["mailto"] == "test@example.org" for r in seen)

    dmn = rows["Doe_SalienceNetwork"]
    assert (dmn.current, dmn.suggested, dmn.status, dmn.embargo, dmn.license,
            dmn.openalex_id, dmn.pmc) == ("gold", "gold", "gold", "", "cc-by", "W111",
                                          "yes (OpenAlex)")
    hubs = rows["Moreau_AttentionHubs"]
    # free at the publisher (bronze), but the venue allows your own copy: green wins
    assert (hubs.current, hubs.suggested, hubs.status, hubs.embargo, hubs.license) == \
        ("", "green, 12 mo", "green", "12", "")
    assert "venue default (green, 12 mo)" in hubs.why and "also free at the publisher" in hubs.why
    assert hubs.differs and not dmn.differs

    # you correct the sheet (say the accepted manuscript may be posted at once), then apply it
    sheet = write_sheet(list(rows.values()), repo / "build" / "reports" / "oa-review.csv")
    edit(sheet, "Moreau_AttentionHubs", status="Green", embargo="0")
    written = apply(db, read_sheet(sheet), today=dt.date(2026, 11, 19))
    assert sorted(written) == ["Doe_SalienceNetwork", "Moreau_AttentionHubs"]

    db = Database.load(Paths(repo))
    hubs = db.publications["Moreau_AttentionHubs"]
    assert (hubs.oa.status, hubs.oa.embargo, hubs.oa.license, hubs.oa.checked.iso()) == \
        ("green", 0, None, "2026-11-19")
    assert hubs.ids.openalex == "W222"
    text = (repo / "data/publications/Moreau_AttentionHubs.yaml").read_text()
    assert "oa: {status: green, embargo: 0, checked: 2026-11-19}\n" in text
    dmn = db.publications["Doe_SalienceNetwork"]
    assert (dmn.oa.status, dmn.oa.embargo, dmn.oa.license) == ("gold", None, "cc-by")
    raw = yamlio.load(repo / "data" / "publications" / "Doe_SalienceNetwork.yaml")
    assert list(raw).index("oa") > list(raw).index("ids")  # stays in place
    assert not [i for i in validate(db) if i.level == "error"]


def test_bronze_when_the_venue_is_closed(repo):
    path = repo / "data" / "venues.yaml"
    path.write_text(path.read_text().replace("oa_default: green\n    embargo_default: 12\n",
                                             "oa_default: closed\n"))
    hubs = {r.id: r for r in check(Database.load(Paths(repo)), http(repo, []))}[
        "Moreau_AttentionHubs"]
    assert (hubs.suggested, hubs.status, hubs.embargo) == ("bronze", "bronze", "")
    assert "free-after delay" in hubs.why  # you enter the publisher's delay


@pytest.mark.parametrize(("values", "message"), [
    ({"status": "bought"}, "bought"),
    ({"status": "green", "embargo": ""}, "needs an embargo"),
    ({"status": "bronze", "embargo": "six"}, "not a number"),
    ({"status": "closed", "embargo": "6"}, "only for green and bronze"),
])
def test_read_sheet_rejects(repo, values, message):
    rows = check(Database.load(Paths(repo)), http(repo, []))
    sheet = write_sheet(rows, repo / "oa.csv")
    edit(sheet, "Moreau_AttentionHubs", **values)
    with pytest.raises(ValueError, match=message):
        read_sheet(sheet)


def test_licence_in_hybrid_journal_is_not_trusted(repo):
    # PNAS deposits a CC licence even for paywalled papers: only a fully OA venue counts
    path = repo / "data" / "venues.yaml"
    path.write_text(path.read_text().replace("model: gold", "model: hybrid"))
    rows = {r.id: r for r in check(Database.load(Paths(repo)), http(repo, []))}
    dmn = rows["Doe_SalienceNetwork"]
    assert dmn.suggested == "" and (dmn.status, dmn.license) == ("gold", "cc-by-nc-nd")  # kept
    assert "only if OA was bought" in dmn.why
    # with a green default the suggestion is green, but a paper you marked gold stays gold
    path.write_text(path.read_text().replace("model: hybrid", "model: hybrid\n    oa_default: "
                                             "green\n    embargo_default: 0"))
    dmn = {r.id: r for r in check(Database.load(Paths(repo)), http(repo, []))}[
        "Doe_SalienceNetwork"]
    assert (dmn.suggested, dmn.status, dmn.embargo) == ("green, 0 mo", "gold", "")
    assert "kept gold as you set it" in dmn.why


def test_unlicensed_paper_in_open_venue_is_left_to_you(repo):
    # a journal that turned fully OA later: no accepted-manuscript route is listed any more,
    # which says nothing about an older paper
    WORKS_ = dict(WORKS)
    WORKS_["10.5555/ni.2021.118758"] = WORKS["10.5555/ni.2021.118758"] | {
        "primary_location": {"license": None}}

    def handler(request: httpx.Request) -> httpx.Response:
        body = WORKS_.get(request.url.path.split("doi:", 1)[1])
        return httpx.Response(200, json=body) if body else httpx.Response(404)

    db = Database.load(Paths(repo))
    dmn = {r.id: r for r in check(db, Http(repo, transport=httpx.MockTransport(handler)))}[
        "Doe_SalienceNetwork"]
    assert dmn.suggested == "" and dmn.status == "gold" and "check by hand" in dmn.why
