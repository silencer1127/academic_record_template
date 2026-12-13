import datetime as dt

import pytest
from pydantic import ValidationError

from acad.models.common import PartialDate
from acad.models.publication import OpenAccess, Publication
from acad.webcopy import add_months, embargo_ending, pmc_pdf, web_pdf

TODAY = dt.date(2026, 11, 21)
PMC = "https://pmc.ncbi.nlm.nih.gov/articles/PMC1/pdf/"


def pub(oa, date=None, **ids) -> Publication:
    return Publication.model_validate({
        "id": "Doe_Test", "type": "journal_article", "status": "published", "title": "T",
        "authors": [{"name": "Doe, Jian"}], "journal": {"name": "J"},
        "date": date or {"published": "2025-12"}, "oa": oa,
        "ids": {"doi": "10.1/x"} | ids})


def files(p, have, today=TODAY):
    w = web_pdf(p, set(have), today)
    return w.source, w.url, [(n.level, n.file) for n in w.needs]


def test_dates():
    assert PartialDate(2025, 12).last_day() == dt.date(2025, 12, 31)
    assert PartialDate(2024, 2).last_day() == dt.date(2024, 2, 29)
    assert PartialDate(2025).last_day() == dt.date(2025, 12, 31)
    assert add_months(dt.date(2025, 8, 31), 6) == dt.date(2026, 2, 28)


def test_gold_prefers_the_publisher_pdf():
    gold = pub({"status": "gold"}, pmcid="PMC1")
    assert files(gold, ["publisher", "author", "pmc"]) == ("publisher", None, [])
    # meanwhile the author or PMC copy, and a reminder to add publisher.pdf
    assert files(gold, ["author", "pmc"]) == ("author", None, [("missing", "publisher.pdf")])
    assert files(gold, ["pmc"])[0] == "pmc"
    assert files(gold, []) == (None, PMC, [("missing", "publisher.pdf")])  # icon opens PMC


def test_green():
    green = pub({"status": "green", "embargo": 12}, pmcid="PMC1")  # embargo ends 2026-12-31
    # under embargo: nothing hosted, the PMC copy is linked, no reminders yet
    assert files(green, ["author"], dt.date(2026, 12, 30)) == (None, PMC, [])
    after = dt.date(2026, 12, 31)
    assert files(green, ["publisher", "author", "pmc"], after) == ("author", None, [])
    assert files(green, ["publisher"], after) == (
        None, PMC, [("warning", "author.pdf"), ("missing", "pmc.pdf")])
    assert files(green, ["pmc"], after) == ("pmc", None, [("warning", "author.pdf")])
    # no PMC copy: a warning only, and no icon
    lone = pub({"status": "green", "embargo": 0})
    w = web_pdf(lone, set(), TODAY)
    assert (w.source, w.url, w.icon) == (None, None, False)
    assert [n.level for n in w.needs] == ["warning"]
    # the online date comes first
    early = pub({"status": "green", "embargo": 6},
                date={"online": "2025-03-10", "published": "2025-12"})
    assert files(early, ["author"], dt.date(2025, 9, 10))[0] == "author"
    assert files(pub({"status": "green"}), ["author"])[0] is None  # no embargo: never posted


def test_bronze_and_closed_link_to_pmc():
    for oa in ({"status": "bronze", "embargo": 0}, {"status": "closed"}):
        assert files(pub(oa, pmcid="PMC1"), ["publisher", "author", "pmc"]) == (None, PMC, [])
        assert files(pub(oa), ["author"]) == (None, None, [])  # no icon


def test_overrides():
    closed = {"status": "closed", "web": "pmc"}  # e.g. a PMC copy under a CC licence
    assert files(pub(closed, pmcid="PMC1"), ["pmc"]) == ("pmc", None, [])
    assert files(pub(closed, pmcid="PMC1"), []) == (None, PMC, [("missing", "pmc.pdf")])
    link = {"status": "closed", "web": "link", "link": "https://inst.test/p"}
    assert files(pub(link), ["publisher"]) == (None, "https://inst.test/p", [])
    assert not web_pdf(pub({"status": "gold", "web": "none"}), {"publisher"}, TODAY).icon


def test_pmc_delay_before_july_2025():
    p = pub({"status": "closed"}, date={"published": "2025-03-10"}, pmcid="PMC1")
    assert pmc_pdf(p, dt.date(2025, 6, 1)) is None  # within 12 months under the old NIH rule
    assert pmc_pdf(p, dt.date(2026, 3, 10)) == PMC
    new = pub({"status": "closed"}, date={"published": "2025-09-01"}, pmcid="PMC1")
    assert pmc_pdf(new, dt.date(2025, 9, 2)) == PMC


def test_embargo_ending():
    soon = pub({"status": "green", "embargo": 12})  # 2026-12-31
    later = pub({"status": "green", "embargo": 24})
    assert [d for _, d in embargo_ending([soon, later], TODAY)] == [dt.date(2026, 12, 31)]


def test_embargo_only_for_green_and_bronze():
    with pytest.raises(ValidationError, match="only for green and bronze"):
        OpenAccess(status="gold", embargo=0)
    with pytest.raises(ValidationError):
        OpenAccess(status="green", embargo=-1)
    with pytest.raises(ValidationError):
        OpenAccess(status="none")
