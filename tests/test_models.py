import datetime as dt

import pytest
from pydantic import ValidationError

from acad.ids import check_id
from acad.models.common import Author, Dated, PartialDate, normalize_name
from acad.models.publication import Publication
from acad.models.talk import Talk

ME = {"name": "Doe, Jian"}


def pub(**overrides):
    base = {
        "id": "Doe_Example",
        "type": "journal_article",
        "status": "published",
        "title": "An example",
        "authors": [ME, {"name": "Okafor, Brian L."}],
        "journal": {"name": "NeuroImage"},
    }
    base.update(overrides)
    return Publication.model_validate(base)


# -- PartialDate ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "iso"),
    [("2021", "2021"), (2021, "2021"), ("2021-02", "2021-02"), ("2021-2-3", "2021-02-03"),
     (dt.date(2021, 2, 15), "2021-02-15")],
)
def test_partial_date_parse(value, iso):
    assert PartialDate.parse(value).iso() == iso


@pytest.mark.parametrize("value", ["2021-13", "2021-02-30", "21", "Feb 2021", True])
def test_partial_date_rejects(value):
    with pytest.raises(ValueError):
        PartialDate.parse(value)


def test_partial_date_order_unknown_parts_first():
    dates = [PartialDate.parse(x) for x in ["2021-03", "2021", "2020-12-01", "2021-03-02"]]
    assert [d.iso() for d in sorted(dates)] == ["2020-12-01", "2021", "2021-03", "2021-03-02"]


# -- Dated -----------------------------------------------------------------------------------


def test_dated_start_or_periods():
    assert Dated(start="2020").is_current(dt.date(2030, 1, 1))
    two = Dated(periods=[{"start": "2012-05", "end": "2012-08"},
                         {"start": "2013-02", "end": "2013-07"}])
    assert two.first_start.iso() == "2012-05"
    assert not two.is_current(dt.date(2026, 1, 1))
    with pytest.raises(ValidationError):
        Dated()
    with pytest.raises(ValidationError):
        Dated(start="2020", periods=[{"start": "2021"}])
    with pytest.raises(ValidationError):
        Dated(start="2021", end="2020")


# -- Authors ---------------------------------------------------------------------------------


def test_author_name_parts():
    a = Author(name="Okafor, Brian L.")
    assert (a.last, a.given) == ("Okafor", "Brian L.")
    assert normalize_name("Okafor,  Brian L.") == normalize_name("okafor, brian l")


@pytest.mark.parametrize("name", ["Doe Jian", "Doe, Jian, Jr.", "Doe, ", ", Jian"])
def test_author_name_rejects(name):
    with pytest.raises(ValidationError):
        Author(name=name)


def test_group_author_needs_no_comma():
    assert Author(name="The ABC Clinical Research Network", group=True).last.startswith("The")


# -- Publication rules -----------------------------------------------------------------------


def test_publication_minimal_ok():
    p = pub(volume=245)  # numbers become strings
    assert p.volume == "245"
    assert p.is_peer_reviewed and not p.is_manuscript


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"followed_by": ["Doe_Other"]}, "followed_by is only for"),
        ({"status": "posted"}, "status 'posted' is not used"),
        ({"journal": None}, "needs `journal`"),
        ({"presentation": "poster"}, "only for abstracts"),
        ({"type": "preprint", "status": "posted", "journal": None}, "needs `server`"),
        ({"type": "abstract", "journal": None}, "needs `event`"),
        ({"type": "thesis", "journal": None}, "needs a `thesis` block"),
        ({"authors": [{"name": "Okafor, Brian L."}, {"name": "Doe, Jian", "equal": "first"},
                      {"name": "Berg, Andreas", "equal": "first"}]}, "equal: first"),
        ({"authors": [{"name": "Doe, Jian", "equal": "senior"}, {"name": "Berg, Andreas"}]},
         "equal: senior"),
        ({"type": "abstract", "journal": None, "event": {"name": "EXS"},
          "followed_by": ["external", "Doe_Other"]}, "'external' cannot be combined"),
    ],
)
def test_publication_rules(overrides, message):
    with pytest.raises(ValidationError, match=message):
        pub(**overrides)


def test_manuscript_may_lack_journal():
    p = pub(status="in_preparation", journal=None)
    assert p.is_manuscript


def test_peer_review_defaults():
    assert not pub(genre="letter").is_peer_reviewed
    assert pub(genre="letter", peer_reviewed=True).is_peer_reviewed
    assert not pub(type="preprint", status="posted", journal=None,
                   server={"name": "bioRxiv"}).is_peer_reviewed


def test_sort_key_chronological_then_online_then_doi():
    a = pub(id="A_X", date={"published": "2021-12", "online": "2021-10"})
    b = pub(id="B_X", date={"published": "2021-12", "online": "2021-11"})
    c = pub(id="C_X", date={"published": "2021-02"})
    undated = pub(id="D_X", status="in_preparation", journal=None)
    assert [p.id for p in sorted([undated, b, a, c], key=Publication.sort_key)] == [
        "C_X", "A_X", "B_X", "D_X"]


def test_unknown_field_is_an_error():
    with pytest.raises(ValidationError, match="Extra inputs"):
        pub(jornal={"name": "typo"})


# -- Talks -----------------------------------------------------------------------------------


def test_talk_requires_exact_date():
    base = {"id": "Talk_2021_06_22_EXS", "title": "T", "kind": "selected_oral",
            "scope": "international"}
    assert Talk.model_validate({**base, "date": "2021-06-22"}).date.is_exact
    with pytest.raises(ValidationError, match="exact date"):
        Talk.model_validate({**base, "date": "2021-06"})


# -- IDs -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rid", "kind", "ok"),
    [
        ("Doe_SalienceNetwork", "journal_article", True),
        ("VanDyke_Sentence", "journal_article", True),
        ("Doe_2021_NeuroImage_Robust", "journal_article", False),
        ("Doe_SalienceNetwork", "preprint", False),
        ("Doe_JPARC_arXiv", "preprint", True),
        ("Amari_EXS2018_AverageTemplate", "abstract", True),
        ("Amari_AverageTemplate", "abstract", False),
        ("Doe_PhD2019", "thesis", True),
        ("Talk_2017_04_18_EXS", "talk", True),
        ("Talk_2017_04_EXS", "talk", False),
        ("Müller_Robust", "journal_article", False),
    ],
)
def test_id_patterns(rid, kind, ok):
    assert (check_id(rid, kind) is None) is ok
