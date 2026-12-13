import shutil
from pathlib import Path

from acad.db import Database
from acad.enrich.audit import compare, variants
from acad.enrich.sources import Found
from acad.models.publication import Publication
from acad.paths import Paths

SAMPLE = Path(__file__).parent / "fixtures" / "sample"


def pub(**extra) -> Publication:
    rec = {"id": "Doe_Test", "type": "journal_article", "status": "published",
           "title": "Mapping the connectivity of the human salience attention network",
           "authors": [{"name": n} for n in (
               "Doe, Jian", "Patel, William H.", "Rosssi, Bastien", "Fischer, Darin D.",
               "Kowalski, Adrian V.", "Hall, Bruce", "Berg, Andreas", "Sato, Kristoffer",
               "Okafor, Brian L.")],
           "journal": {"name": "NeuroImage"}, "volume": "245", "pages": "118758",
           "date": {"published": "2021-12"}}
    return Publication.model_validate(rec | extra)


def found(**extra) -> Found:
    f = Found(doi="10.1/x", title="Mapping the Connectivity of the Human "
                                  "Salience-Attention Network",
              authors=[("Doe", "Jian"), ("Patel", "William"), ("Rossi", "Bastien"),
                       ("Berg", "Andreas"), ("Fischer", "Darin D"), ("Kowalski", "A. V."),
                       ("Hall", "Bruce"), ("Sato", "Kristofer"), ("Okafor", "B. L.")],
              container="Neuroimage", volume="245", pages="118758")
    for k, v in extra.items():
        setattr(f, k, v)
    return f


def fields(diffs):
    return {(d.kind, d.field) for d in diffs}


def test_authors():
    got = fields(compare(pub(), found()))
    assert got == {
        ("authors", "author 3 surname"),  # Rosssi / Rossi
        ("authors", "author 7 order (position 7 here, 4 in Crossref)"),  # Berg moved
        ("authors", "author 8 first name"),  # Kristoffer / Kristofer
    }  # middle initials (William H. / William), initials (Adrian V. / A. V.), case and
    # "default mode" / "Default-Mode" are fine
    stereo = pub(title="Stereo-electroencephalography guided laser ablation")
    f = found(authors=[], title="Stereoelectroencephalography‐guided laser ablation")
    assert fields(compare(stereo, f)) == {("punctuation", "title")}
    f.title = "Stereoelectroencephalography-guided laser surgery"
    assert fields(compare(stereo, f)) == {("title", "title")}


def test_missing_and_double_names():
    p = pub(authors=[{"name": "Doe, Jian"}, {"name": "Ortiz-Miranda, William"},
                     {"name": "Romero-Alvarez, Jorge"}, {"name": "Extra, Person"}])
    f = found(authors=[("Doe", "Jian"), ("Ortíz", "William"), ("Alvarez‐Romero", "Jorge A."),
                       ("Newcomer", "Nina")])
    got = fields(compare(p, f))
    assert ("authors", "author 2 surname") in got and ("authors", "author 3 surname") in got
    assert ("authors", "author 4") in got and ("authors", "Crossref author 4") in got


def test_venue_numbers_dates():
    # a longer form of the journal name is fine; another journal is not
    assert not compare(pub(), found(authors=[], title=None,
                                    container="NeuroImage: Clinical and Translational"))
    assert fields(compare(pub(), found(authors=[], title=None, container="Brain"))) == \
        {("venue", "journal")}
    conf = pub(type="conference_paper", journal=None,
               proceedings={"name": "IEEE 22nd International Symposium on Biomedical Imaging"},
               event={"name": "IEEE 22nd International Symposium on Biomedical Imaging"})
    f = found(authors=[], title=None,
              container="2026 IEEE 23rd International Symposium on Biomedical Imaging (ISBI)",
              event_name="2026 IEEE 23rd International Symposium on Biomedical Imaging (ISBI)")
    assert fields(compare(conf, f)) == {("venue", "proceedings"), ("venue", "event")}
    # the same meeting written another way is fine
    f.container = f.event_name = "2026 23rd IEEE International Symposium on Biomedical Imaging"
    conf = pub(type="conference_paper", journal=None,
               proceedings={"name": "IEEE 23rd International Symposium on Biomedical Imaging"})
    assert not compare(conf, f)
    f = found(authors=[], title=None, volume="246", pages="118758-118770")
    f.published = None
    assert fields(compare(pub(), f)) == {("numbers", "volume"), ("numbers", "pages")}
    from acad.models.common import PartialDate
    f = found(authors=[], title=None, online=PartialDate(2022, 1, 3))
    assert fields(compare(pub(), f)) == {("dates", "year")}


def test_variants(tmp_path):
    shutil.copytree(SAMPLE, tmp_path, dirs_exist_ok=True)
    path = tmp_path / "data" / "publications" / "Doe_EXS2021_SalienceNetwork.yaml"
    path.write_text(path.read_text().replace('"Okafor, Brian L."}',
                                             '"Okafor, Brian L."}\n  - {name: "Rosssi, Bastien"}'))
    found_ = variants(Database.load(Paths(tmp_path)))
    assert [(v.a, v.b) for v in found_] == [("Rossi, Bastien", "Rosssi, Bastien")]
    assert found_[0].b_ids == ["Doe_EXS2021_SalienceNetwork"]


def test_people_file_spellings_are_not_differences():
    """A name corrected on purpose (people.yaml) is not reported against Crossref's print."""
    from acad.models.person import Person
    from acad.people import People

    p = pub(authors=[{"name": "Doe, Jian"}, {"name": "Turner, Kenneth N."}])
    f = found(authors=[("Doe", "Jian"), ("Turner", "Ken")])
    assert ("authors", "author 2 first name") in fields(compare(p, f))
    people = People([Person(name="Turner, Kenneth N.", fix=["Turner, Ken"])])
    assert not [d for d in compare(p, f, people) if d.kind == "authors"]


def test_enrich_take_authors_uses_people_spelling():
    from acad.enrich.enrich import crossref_authors
    from acad.models.person import Person
    from acad.people import People

    p = pub(authors=[{"name": "Doe, Jian"}])
    f = found(authors=[("Doe", "Jian"), ("Muller", "Sergul"), ("Turner", "Ken")])
    people = People([Person(name="Müller, Sergül"),
                     Person(name="Turner, Kenneth N.", fix=["Turner, Ken"])])
    assert [a["name"] for a in crossref_authors(p, f, people)] == [
        "Doe, Jian", "Müller, Sergül", "Turner, Kenneth N."]
