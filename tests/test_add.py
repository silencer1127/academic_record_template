import shutil
from pathlib import Path

import httpx
import pytest

from acad.add import AddError, draft, write
from acad.db import Database
from acad.enrich.http import Http
from acad.paths import Paths
from acad.validate import validate
from acad.venues import append, new_entries

SAMPLE = Path(__file__).parent / "fixtures" / "sample"


def work(doi, kind="journal-article", title="Attention Hubs In The Human Brain With FMRI",
         container="Human Brain Mapping", **extra):
    msg = {"DOI": doi, "type": kind, "title": [title],
           "author": [{"family": "Moreau", "given": "Morgan K."},
                      {"family": "Patel", "given": "W."},
                      {"family": "Doe", "given": "Jian"},
                      {"family": "Ortiz-O’Brien", "given": "Kristen"}],
           "container-title": [container], "volume": "47", "article-number": "e70001",
           "published-online": {"date-parts": [[2026, 10, 2]]}, "publisher": "Wiley",
           "ISSN": ["1065-9471"],
           "license": [{"URL": "http://creativecommons.org/licenses/by/4.0/",
                        "content-version": "vor", "delay-in-days": 0}],
           "abstract": "<jats:title>Abstract</jats:title><jats:p>First part.</jats:p>"
                       "<jats:p>Second <jats:italic>part</jats:italic>.</jats:p>"}
    return msg | extra


WORKS = {
    "10.1000/new.1": work("10.1000/new.1"),
    "10.1000/new.2": work("10.1000/new.2", container="Journal of Tests", ISSN=["1234-5678"]),
    "10.1101/2026.01.01.1": work(
        "10.1101/2026.01.01.1", kind="posted-content", subtype="preprint",
        title="Mapping the connectivity of the human salience-attention network",
        institution=[{"name": "bioRxiv"}], posted={"date-parts": [[2026, 1, 2]]}),
}


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    shutil.copytree(SAMPLE, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv("ACAD_CONTACT_EMAIL", "test@example.org")
    append(Database.load(Paths(tmp_path)), new_entries(Database.load(Paths(tmp_path))))
    path = tmp_path / "data" / "venues.yaml"
    path.write_text(path.read_text().replace("  - name: Human Brain Mapping\n",
                                             "  - name: Human Brain Mapping\n"
                                             "    oa_default: gold\n"))
    return tmp_path


@pytest.fixture
def http(repo) -> Http:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            doi = request.url.path.split("/works/", 1)[1]
            msg = WORKS.get(doi)
            return httpx.Response(200, json={"message": msg}) if msg else httpx.Response(404)
        ids = request.url.params["ids"].split(",")
        return httpx.Response(200, json={"records": [
            {"doi": d, "pmid": 4200001} if d == "10.1000/new.1" else {"doi": d,
                                                                       "status": "error"}
            for d in ids]})
    return Http(repo, transport=httpx.MockTransport(handler))


def test_journal_article(repo, http):
    db = Database.load(Paths(repo))
    d = draft(db, http, "https://doi.org/10.1000/new.1")
    r = d.record
    assert (r["type"], r["status"]) == ("journal_article", "published")
    assert r["title"] == "Attention hubs in the human brain with fMRI"
    assert r["authors"][0] == {"name": "Moreau, Morgan K.", "mentee": True}
    assert r["authors"][3]["name"] == "Ortiz-O'Brien, Kristen"  # plain apostrophe
    # checked against people.yaml: a likely match and a new person are listed for you
    assert any("Patel, W. is not in people.yaml; may be Patel, William H." in n
               for n in d.notes)
    assert any("Ortiz-O'Brien, Kristen is new" in n for n in d.notes)
    assert r["journal"] == {"name": "Human Brain Mapping", "abbrev": "Hum Brain Mapp"}
    assert r["oa"] == {"status": "gold", "license": "cc-by"}
    assert r["ids"] == {"doi": "10.1000/new.1", "pmid": "4200001"}
    assert r["abstract"] == "First part.\n\nSecond part."
    assert (r["volume"], r["article_number"]) == ("47", "e70001")
    assert d.suggested_id == "Moreau_AttentionHubs" and d.venue_entry is None

    with pytest.raises(AddError, match="already used"):  # the suggestion is taken
        write(db, d, d.suggested_id)
    with pytest.raises(AddError, match="pattern"):
        write(db, d, "moreau hubs")
    path, issues = write(db, d, "Moreau_HubsFMRI")
    assert path == "data/publications/Moreau_HubsFMRI.yaml"
    assert not [i for i in issues if i.level == "error"]
    text = (repo / path).read_text()
    assert "  - {name: 'Moreau, Morgan K.', mentee: true}\n" in text
    assert "date: {online: 2026-10-02}\n" in text

    db = Database.load(Paths(repo))
    with pytest.raises(AddError, match="already in the database as Moreau_HubsFMRI"):
        draft(db, http, "10.1000/NEW.1")


def test_new_venue_is_added(repo, http):
    db = Database.load(Paths(repo))
    d = draft(db, http, "10.1000/new.2")
    assert d.venue_entry == {"name": "Journal of Tests", "kind": "journal",
                             "publisher": "Wiley", "issn": ["1234-5678"]}
    assert "oa" not in d.record and any("new venue" in n for n in d.notes)
    write(db, d, "Moreau_TestJournal")
    db = Database.load(Paths(repo))
    assert any(v.name == "Journal of Tests" for v in db.section("venues.yaml"))
    assert not [i for i in validate(db) if i.level == "error"]


def test_preprint(repo, http):
    db = Database.load(Paths(repo))
    d = draft(db, http, "10.1101/2026.01.01.1")
    assert (d.record["type"], d.record["status"]) == ("preprint", "posted")
    assert d.record["server"] == {"name": "bioRxiv"}
    assert d.suggested_id == "Moreau_MappingConnectivity_bioRxiv"
    assert any("earlier version of Doe_SalienceNetwork" in n for n in d.notes)
    assert "oa" not in d.record and d.venue_entry is None


def test_unknown_doi(repo, http):
    with pytest.raises(AddError, match="DataCite"):
        draft(Database.load(Paths(repo)), http, "10.48550/arXiv.2601.00001")


def test_green_default_brings_the_embargo(repo, http):
    path = repo / "data" / "venues.yaml"
    path.write_text(path.read_text().replace("oa_default: gold\n",
                                             "oa_default: green\n    embargo_default: 12\n"))
    d = draft(Database.load(Paths(repo)), http, "10.1000/new.1")
    assert d.record["oa"] == {"status": "green", "embargo": 12}
    path.write_text(path.read_text().replace("    embargo_default: 12\n", ""))
    d = draft(Database.load(Paths(repo)), http, "10.1000/new.1")
    assert d.record["oa"] == {"status": "green"}
    assert any("no `embargo_default`" in n for n in d.notes)
