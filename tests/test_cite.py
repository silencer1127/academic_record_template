"""Citation rules (HMS / ICMJE) and the writers."""

import pytest

from acad.cite import Style, author_name, cite, initials, page_range
from acad.models.common import Author
from acad.models.publication import Publication
from acad.writers import html_runs, plain, typst, typst_escape


def me(a: Author) -> bool:
    return a.name == "Doe, Jian"


def pub(**fields) -> Publication:
    base = {"id": "X_Test", "type": "journal_article", "status": "published", "title": "A title",
            "authors": [{"name": "Doe, Jian"}, {"name": "Okafor, Brian L."}],
            "journal": {"name": "Human Brain Mapping", "abbrev": "Hum. Brain Mapp."},
            "date": {"published": 2025}}
    base.update(fields)
    return Publication.model_validate(base)


@pytest.mark.parametrize("given, expected", [
    ("Brian L.", "BL"), ("Wen-Ming", "WM"), ("W. Dale", "WD"), ("Jian", "J"),
    ("Marie-Anne", "MA"), ("", ""),
])
def test_initials(given, expected):
    assert initials(given) == expected


@pytest.mark.parametrize("name, expected", [
    ("Okafor, Brian L.", "Okafor BL"),
    ("van der Kamp, Andre", "van der Kamp A"),
    ("Mac Lean, Christine L.", "Mac Lean CL"),
    ("Zéller, Lilla", "Zéller L"),
    ("Gallo, Joseph T.", "Gallo JT"),
])
def test_author_name(name, expected):
    assert author_name(Author(name=name)) == expected


def test_group_author_kept():
    assert author_name(Author(name="The TRACK-TBI Investigators", group=True)) == \
        "The TRACK-TBI Investigators"


@pytest.mark.parametrize("pages, expected", [
    ("117-131", "117–31"), ("1549-1558", "1549–58"), ("15-19", "15–9"),
    ("198-205", "198–205"), ("1-5", "1–5"), ("2845–2848", "2845–8"), ("e12", "e12"),
    ("99-101", "99–101"), ("100-109", "100–9"),
])
def test_page_range(pages, expected):
    assert page_range(pages) == expected


def test_journal_full():
    c = cite(pub(volume=46, issue=14, article_number="e70352"), me)
    assert c.text == "Doe J, Okafor BL. A title. Human Brain Mapping. 2025;46(14):e70352."
    assert c.runs[0].style == "bold"


@pytest.mark.parametrize("fields, tail", [
    ({"volume": 141, "issue": 1, "pages": "117-131"}, "2025;141(1):117–31."),
    ({"volume": 172, "pages": "740-752"}, "2025;172:740–52."),
    ({"volume": 33, "issue": 2}, "2025;33(2)."),
    ({"article_number": "121224"}, "2025:121224."),
    ({}, "2025."),
    ({"status": "accepted", "date": {}}, "In press."),
])
def test_journal_tail_variants(fields, tail):
    assert cite(pub(**fields), me).text.endswith("Human Brain Mapping. " + tail)


def test_title_question_mark_gets_no_period():
    assert "Why? Human Brain Mapping." in cite(pub(title="Why?"), me).text


def test_abbreviated_journal_names():
    c = cite(pub(), me, Style(journal_names="abbrev"))
    assert "Hum Brain Mapp. 2025." in c.text


def test_markers_equal_and_mentee():
    authors = [{"name": "Zhao, Lin", "mentee": True, "equal": "first"},
               {"name": "Doe, Jian", "equal": "first"}, {"name": "Williams, J."},
               {"name": "Hall, Bruce", "equal": "senior"},
               {"name": "Amini, Iman", "equal": "senior"}]
    c = cite(pub(authors=authors), me)
    assert c.text.startswith("Zhao L*,**, Doe J*, Williams J, Hall B*, Amini I*. ")
    assert [r.style for r in c.runs[:4]] == ["plain", "sup", "plain", "bold"]


def test_mentee_first_author_without_equal():
    authors = [{"name": "Fuller, Holly J.", "mentee": True}, {"name": "Doe, Jian"}]
    assert cite(pub(authors=authors), me).text.startswith("Fuller HJ**, Doe J. ")


def test_mentee_marker_only_for_first_authors():
    authors = [{"name": "Doe, Jian"}, {"name": "Arslan, Alexander S.", "mentee": True}]
    assert cite(pub(authors=authors), me).text.startswith("Doe J, Arslan AS. ")


def test_conference_paper():
    c = cite(pub(type="conference_paper", journal=None, pages="476-480",
                 proceedings={"name": "Proc. SPIE Medical Imaging 2019: Image Processing"},
                 event={"name": "SPIE MI", "city": "San Diego", "region": "CA", "country": "USA"},
                 date={"published": "2019-03"}, ids={"doi": "10.1117/12.1"}), me)
    assert c.text.endswith("A title. Proc SPIE Medical Imaging 2019: Image Processing; 2019 Mar; "
                           "San Diego, CA, USA. p. 476–80.")
    assert c.link == "https://doi.org/10.1117/12.1"


def test_abstract_with_award():
    c = cite(pub(type="abstract", journal=None, awards=["Poster Playlist Highlight"],
                 event={"name": "27th Annual Meeting of the EXS", "city": "Seoul",
                        "country": "Korea", "start": "2021-06-21"},
                 ids={"doi": "10.1182/blood-1"}), me)
    assert c.link is None  # abstract links are bookkeeping only
    assert c.text.endswith("A title. 27th Annual Meeting of the EXS; 2021 Jun; Seoul, Korea.")
    assert [k.text for k in c.children] == ["Poster Playlist Highlight"]


def test_preprint():
    c = cite(pub(type="preprint", status="posted", journal=None, server={"name": "bioRxiv"}), me)
    assert c.text.endswith("A title. bioRxiv, 2025.")


def test_thesis():
    c = cite(pub(type="thesis", journal=None, authors=[{"name": "Doe, Jian"}],
                 thesis={"degree": "Ph.D.", "school": "Example University",
                         "location": "Springfield, MA", "pages": 180},
                 date={"published": "2019-05"}, awards=["Example Thesis Prize"]), me)
    assert c.children == []
    assert c.text == ("Doe J. A title [dissertation]. [Springfield (MA)]. "
                      "Example University; 2019. 180p.")


def test_commentary_nested():
    c = cite(pub(commentaries=[{
        "authors": [{"name": "Burton, Grace L."}], "title": "Notes on 2024",
        "journal": {"name": "Example Neurology"}, "volume": 24, "issue": 1,
        "pages": "13-15", "date": {"published": 2025}, "ids": {"doi": "10.1016/x"}}]), me)
    (child,) = c.children
    assert child.text == "Burton GL. Notes on 2024. Example Neurology. 2025;24(1):13–5."
    assert child.link == "https://doi.org/10.1016/x"


def test_unsupported_type_raises():
    with pytest.raises(NotImplementedError):
        cite(pub(type="book", journal=None), me)


def test_writers():
    c = cite(pub(authors=[{"name": "Doe, Jian", "equal": "first"},
                          {"name": "Okafor, Brian L.", "equal": "first"}],
                 title="Fast [gamma] #1 in C++"), me)
    assert plain(c.runs).startswith("Doe J*, Okafor BL*. ")
    assert typst(c.runs).startswith(r"#strong[Doe J]#super[\*], Okafor BL#super[\*]. ")
    assert r"Fast \[gamma\] \#1 in C\+\+." in typst(c.runs)
    assert html_runs(c.runs).startswith("<strong>Doe J</strong><sup>*</sup>, ")
    assert typst_escape("a // b - c") == r"a \/\/ b \- c"
    assert typst_escape("141(1):117\u201331") == "141(1):117\u2013\u206031"
