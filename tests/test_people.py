"""People's names: the Person model, matching levels, sorting the file, `acad people`."""

import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from acad import yamlio
from acad.cli import app
from acad.db import Database
from acad.models.person import Person
from acad.paths import Paths
from acad.people import People, compact, occurrences, similar, sort_file, sort_key

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
runner = CliRunner()


def P(name, **kw):
    if "not_" in kw:
        kw["not"] = kw.pop("not_")
    return Person.model_validate({"name": name, **kw})


PEOPLE = People([
    P("Okafor, Brian L.", fix=["Okafor, Brian E."]),
    P("Müller, Sergül"),
    P("Herrera, Juan Eugenio"),
    P("Smith, Anna", accept=["Jones, Anna"]),
    P("Kim, Eun Young"),
    P("Kim, Soyoung"),
    P("Garcia-Varela, Pilar"),
    P("Klein, Daniel B."),
    P("Ward, Nicholas S."),
    P("Zhang, Wei", not_=["Zhang, Wei L."]),
    P("Van Dyke, Nicholas"),
])


def kind(name):
    return PEOPLE.match(name).kind


# -- the model ----------------------------------------------------------------------------------

def test_person_requires_last_given():
    with pytest.raises(ValidationError):
        P("Brian Okafor")
    with pytest.raises(ValidationError):
        P("Okafor, Brian", fix=["Brian Okafor"])
    assert P("Zhang, Wei", not_=["Zhang, Wei L."]).not_ == ["Zhang, Wei L."]


# -- matching levels ----------------------------------------------------------------------------

def test_exact_accepted_fix():
    assert kind("Okafor, Brian L.") == "exact"
    assert kind("Jones, Anna") == "accepted"
    m = PEOPLE.match("Okafor, Brian E.")
    assert m.kind == "fix" and m.correction == "Okafor, Brian L."
    assert PEOPLE.match("Okafor, Brian L.").ok and PEOPLE.match("Jones, Anna").ok


@pytest.mark.parametrize("name, canonical", [
    ("Muller, Sergul", "Müller, Sergül"),  # accents dropped (Crossref often does)
    ("VanDyke, Nicholas", "Van Dyke, Nicholas"),  # spacing
    ("Okafor, Brian L", "Okafor, Brian L."),  # period
    ("OKAFOR, Brian L.", "Okafor, Brian L."),  # case
    ("Garcia Varela, Pilar", "Garcia-Varela, Pilar"),  # hyphen
])
def test_cosmetic_differences_are_corrected(name, canonical):
    m = PEOPLE.match(name)
    assert m.kind == "cosmetic" and m.correction == canonical


@pytest.mark.parametrize("name, canonical", [
    ("Okafor, Brian", "Okafor, Brian L."),  # middle name missing
    ("Okafor, B.", "Okafor, Brian L."),  # initial only
    ("Okafor, Brian L.q", "Okafor, Brian L."),  # typo
    ("Herrera, J. Eugenio", "Herrera, Juan Eugenio"),  # initial + second name
    ("Herrera, Eugenio J.", "Herrera, Juan Eugenio"),  # swapped
    ("Klein, Dan", "Klein, Daniel B."),  # short form
    ("Ward, Nick", "Ward, Nicholas S."),  # nickname
    ("Garcia, Pilar", "Garcia-Varela, Pilar"),  # one part of a double surname
    ("Okafr, Brian L.", "Okafor, Brian L."),  # surname typo
])
def test_partial_matches_offer_the_person(name, canonical):
    m = PEOPLE.match(name)
    assert m.kind == "partial" and m.correction is None
    assert m.candidates[0].name == canonical


def test_different_given_names_are_different_people():
    assert kind("Kim, Sahar") == "none"  # same surname only
    assert kind("Okafor, Michael") == "none"
    assert kind("Nobody, Known") == "none"


def test_same_surname_candidates_are_ranked():
    m = PEOPLE.match("Kim, E. Y.")
    assert m.kind == "partial" and [p.name for p in m.candidates] == ["Kim, Eun Young"]


def test_not_list_stops_the_question():
    assert kind("Zhang, Wei L.") == "none"  # someone else: add them as their own person
    assert kind("Zhang, W.") == "partial"


def test_cosmetic_with_two_people_is_partial():
    people = People([P("Doe, Jian"), P("Doe, Ji An")])
    m = people.match("Doe, Ji-an")
    assert m.kind == "partial" and len(m.candidates) == 2


def test_helpers():
    assert compact("Mac Lean, Christine L.") == compact("MacLean, Christine L")
    assert similar("Roe, Richard", "Roe, Richard M.")
    assert not similar("Brown, Allison", "Brown, W. Dale")
    names = ["Zeller, Lilla", "Müller, Sergül", "Muller, Ahmet", "Mac Lean, Christine L."]
    assert sorted(names, key=sort_key) == [
        "Mac Lean, Christine L.", "Muller, Ahmet", "Müller, Sergül", "Zeller, Lilla"]


# -- the file -----------------------------------------------------------------------------------

@pytest.fixture
def repo(tmp_path):
    shutil.copytree(SAMPLE, tmp_path, dirs_exist_ok=True)
    (tmp_path / "pyproject.toml").write_text("")
    return tmp_path


PEOPLE_YAML = """\
# header comment stays on top
- name: Zeller, Lilla
- name: Müller, Sergül  # keeps the accent
  fix: ["Muller, S."]
- name: Okafor, Brian L.
  notes: co-mentor
"""


def test_sort_file_keeps_comments_and_writes_names_schema(repo):
    path = repo / "data" / "people.yaml"
    path.write_text(PEOPLE_YAML, encoding="utf-8")
    paths = Paths(repo)
    assert sort_file(paths) is True
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# header comment stays on top\n- name: Müller, Sergül")
    assert "Müller, Sergül  # keeps the accent" in text
    assert [e["name"] for e in yamlio.load(path)] == [
        "Müller, Sergül", "Okafor, Brian L.", "Zeller, Lilla"]
    schema = (repo / "schemas" / "people-names.schema.json").read_text(encoding="utf-8")
    assert '"Müller, Sergül"' in schema  # UTF-8, not \u escapes
    assert sort_file(paths) is False  # already sorted
    db = Database.load(paths)
    assert not [i for i in db.issues if "people" in str(i.file)]
    assert People.from_db(db).match("Muller, S.").correction == "Müller, Sergül"


def test_unquoted_flow_list_gets_a_hint(repo):
    (repo / "data" / "people.yaml").write_text("- name: Okafor, Brian L.\n  fix: [Okafor, Brian]\n")
    db = Database.load(Paths(repo))
    assert any("quotes" in i.message for i in db.issues)


def test_bad_entry_is_reported_with_line(repo):
    (repo / "data" / "people.yaml").write_text("- name: Zeller, Lilla\n- name: Brian Okafor\n")
    db = Database.load(Paths(repo))
    bad = [i for i in db.issues if i.file and i.file.name == "people.yaml"]
    assert bad and bad[0].line == 2 and bad[0].level == "error"


def test_cli_sort_and_show(repo):
    (repo / "data" / "people.yaml").write_text(
        "- name: Doe, Jian\n- name: Moreau, Morgan K.\n", encoding="utf-8")
    result = runner.invoke(app, ["people", "sort", "--root", str(repo)])
    assert result.exit_code == 0 and "sorted" in result.output
    result = runner.invoke(app, ["people", "show", "moreau", "--root", str(repo)])
    assert result.exit_code == 0
    assert result.output.startswith("Moreau, Morgan K.\n")
    result = runner.invoke(app, ["people", "show", "Doe, J.", "--root", str(repo)])
    assert "'Doe, J.' may be Doe, Jian" in result.output


# -- acad people seed ---------------------------------------------------------------------------

from acad.peopleseed import (  # noqa: E402
    SHEET,
    SeedError,
    best,
    clean,
    groups,
    plan,
    read_sheet,
    why_check,
)


def test_clean():
    assert clean("Okafor, Brian L.") and clean("O'Hara, Jean-Pierre") and clean("Doe, J.-P.")
    assert not clean("Roe, Richard M.q")


def test_groups_join_transitively():
    names = ["Okafor, Brian", "Okafor, Brian L.", "Okafor, Brian E.", "Kim, Soyoung",
             "Kim, Eun Young", "Kim, Eun Y."]
    got = sorted(sorted(g) for g in groups(names))
    assert got == [["Kim, Eun Y.", "Kim, Eun Young"], ["Kim, Soyoung"],
                   ["Okafor, Brian", "Okafor, Brian E.", "Okafor, Brian L."]]


def test_best_spelling():
    count = {"Okafor, Brian": 4, "Okafor, Brian L.": 47, "Okafor, Brian E.": 1}
    assert best(list(count), count) == "Okafor, Brian L."
    # accents win over a more common unaccented form
    count = {"Muller, Sergul": 2, "Müller, Sergül": 1}
    assert best(list(count), count) == "Müller, Sergül"
    # the fuller name wins even when used less
    count = {"Alvarez-Romero, Jorge": 14, "Alvarez-Romero, Jorge A.": 1}
    assert best(list(count), count) == "Alvarez-Romero, Jorge A."
    # a typo never wins
    count = {"Roe, Richard M.": 1, "Roe, Richard M.q": 5}
    assert best(list(count), count) == "Roe, Richard M."


def test_why_check():
    assert why_check("Okafor, Brian", "Okafor, Brian L.") is None
    assert why_check("Herrera, J. Eugenio", "Herrera, Juan Eugenio") is None
    assert why_check("Muller, Sergul", "Müller, Sergül") is None
    assert "given" in why_check("Okafor, Brian E.", "Okafor, Brian L.")
    assert "given" in why_check("Klein, Dan", "Klein, Daniel B.")
    assert "surname" in why_check("Garcia, Pilar", "Garcia-Varela, Pilar")


def _variant(repo):
    """Give the sample a second spelling: 'Nguyen, Laura' exists; add 'Nguyen, Laura D.'."""
    path = repo / "data" / "publications" / "Doe_SalienceNetwork.yaml"
    text = path.read_text(encoding="utf-8")
    assert '{name: "Hall, Bruce"}' in text
    path.write_text(text.replace('{name: "Hall, Bruce"}', '{name: "Nguyen, Laura D."}'),
                    encoding="utf-8")


def test_seed_sheet_apply_and_write(repo):
    _variant(repo)
    (repo / "data" / "people.yaml").unlink()  # seeding starts from no people file
    result = runner.invoke(app, ["people", "seed", "--root", str(repo)])
    assert result.exit_code == 0, result.output
    sheet = (repo / SHEET).read_text(encoding="utf-8")
    assert "- name: Nguyen, Laura D." in sheet and "- Nguyen, Laura " in sheet
    # a second run doesn't overwrite your edits
    assert runner.invoke(app, ["people", "seed", "--root", str(repo)]).exit_code == 1

    result = runner.invoke(app, ["people", "seed", "--apply", "--root", str(repo)])
    assert result.exit_code == 0 and "1 names to correct" in result.output
    assert not (repo / "data" / "people.yaml").exists()  # preview only

    result = runner.invoke(app, ["people", "seed", "--apply", "--write", "--root", str(repo)])
    assert result.exit_code == 0, result.output
    db = Database.load(Paths(repo))
    assert not [i for i in db.issues if i.level == "error"]
    names = [p.name for p in db.section("people.yaml")]
    assert names == sorted(names, key=sort_key) and "Nguyen, Laura D." in names
    assert "Nguyen, Laura" not in names
    spellings = {o.name for o in occurrences(db)}
    assert "Nguyen, Laura D." in spellings and "Nguyen, Laura" not in spellings
    report = (repo / "build" / "reports" / "people-seed.md").read_text(encoding="utf-8")
    assert "| Nguyen, Laura | Nguyen, Laura D. |" in report
    # seeding is for the first time only
    assert runner.invoke(app, ["people", "seed", "--root", str(repo), "--force"]).exit_code == 1


def test_sheet_must_cover_similar_names(repo):
    _variant(repo)
    (repo / "data" / "people.yaml").unlink()
    db = Database.load(Paths(repo))
    sheet = repo / SHEET
    sheet.parent.mkdir(parents=True)
    sheet.write_text("- name: Nguyen, Laura D.\n", encoding="utf-8")  # 'Nguyen, Laura' left out
    with pytest.raises(SeedError, match="'Nguyen, Laura' is in no entry"):
        plan(db, read_sheet(sheet))
    sheet.write_text("- name: Nguyen, Laura D.\n"
                     "- name: Nguyen, Laura\n  not: ['Nguyen, Laura D.']\n"
                     "- name: Berg, Andreas\n  fix: ['Nguyen, Laura']\n", encoding="utf-8")
    with pytest.raises(SeedError, match="listed under both"):
        read_sheet(sheet)


def test_write_people_one_name_per_line(repo):
    from acad.people import write_people

    path = repo / "data" / "people.yaml"
    path.write_text("# header\n", encoding="utf-8")
    write_people(Paths(repo), [P("O'Hara, Sharon H.", fix=["O'Hara, Sharon", "OHara, S."]),
                               P("Müller, Sergül")])
    assert path.read_text(encoding="utf-8") == (
        "# header\n- name: Müller, Sergül\n- name: O'Hara, Sharon H.\n  fix:\n"
        "  - O'Hara, Sharon\n  - OHara, S.\n")


# -- acad people rename / check -----------------------------------------------------------------

def _text(repo, rel):
    return (repo / rel).read_text(encoding="utf-8")


def _people(repo):
    return {p.name: p for p in Database.load(Paths(repo)).section("people.yaml")}


def test_rename_preview_then_write(repo):
    args = ["people", "rename", "Roe, Richard M.", "Roe, Richard Michael", "--root",
            str(repo)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Richard M. Roe -> Richard Michael Roe" in result.output  # education, First Last
    assert "preview only" in result.output
    assert "Roe, Richard M." in _people(repo)  # nothing written yet
    result = runner.invoke(app, [*args, "--write"])
    assert result.exit_code == 0, result.output
    people = _people(repo)
    assert people["Roe, Richard Michael"].fix == ["Roe, Richard M."]
    assert "advisors: [Richard Michael Roe]" in _text(repo, "data/education.yaml")
    # the record keeps its quoting style
    assert '["Roe, Richard Michael"]' in _text(repo, "data/publications/Doe_PhD2019.yaml")
    db = Database.load(Paths(repo))
    from acad.validate import validate
    assert not [i for i in validate(db) if i.level == "error" or "people.yaml" in i.message]


def test_rename_in_block_style_authors(repo):
    """Authors written one key per line ("- name: Last, Given", no quotes) are renamed in place."""
    path = repo / "data/publications/Moreau_AttentionHubs.yaml"
    text = _text(repo, "data/publications/Moreau_AttentionHubs.yaml")
    path.write_text(text.replace('  - {name: "Moreau, Morgan K.", mentee: true}\n',
                                 "  - name: Moreau, Morgan K.\n    mentee: true\n"),
                    encoding="utf-8")
    result = runner.invoke(app, ["people", "rename", "Moreau, Morgan K.", "Moreau, Morgan Kate",
                                 "--write", "--root", str(repo)])
    assert result.exit_code == 0, result.output
    assert "  - name: Moreau, Morgan Kate\n    mentee: true\n" in path.read_text(encoding="utf-8")
    from acad.validate import validate
    assert not [i for i in validate(Database.load(Paths(repo))) if i.level == "error"]


def test_rename_mentee_and_no_fix(repo):
    result = runner.invoke(app, ["people", "rename", "Patel, William H.", "Patel, William Henry",
                                 "--no-fix", "--write", "--root", str(repo)])
    assert result.exit_code == 0, result.output
    assert "person: Patel, William Henry" in _text(repo, "data/mentees.yaml")
    assert _people(repo)["Patel, William Henry"].fix == []
    db = Database.load(Paths(repo))
    pub = db.publications["Doe_SalienceNetwork"]
    assert db.mentee_for(next(a for a in pub.authors if a.name.startswith("Patel"))) is not None


def test_rename_to_another_person_merges(repo):
    from acad.people import add_persons
    add_persons(Paths(repo), [Person(name="Nguyen, Laura D.")])
    result = runner.invoke(app, ["people", "rename", "Nguyen, Laura", "Nguyen, Laura D.",
                                 "--write", "--root", str(repo)])
    assert result.exit_code == 0 and "merge 'Nguyen, Laura' into 'Nguyen, Laura D.'" \
        in result.output
    people = _people(repo)
    assert "Nguyen, Laura" not in people and people["Nguyen, Laura D."].fix == ["Nguyen, Laura"]
    assert "Nguyen, Laura D." in {o.name for o in occurrences(Database.load(Paths(repo)))}


def test_rename_refuses(repo):
    def run(*a):
        return runner.invoke(app, ["people", "rename", *a, "--root", str(repo)])
    assert "did you mean 'Okafor, Brian L.'" in run("Okafor, Brian", "Okafor, B.").output
    assert run("Nobody, Here", "Nobody, There").exit_code == 1
    # a known spelling of someone else
    assert "known spelling of 'Okafor, Brian L.'" in run("Berg, Andreas", "Okafor, Brian").output
    assert "exactly one comma" in run("Berg, Andreas", "Andreas Berg").output


def test_check_walks_through_problems(repo):
    pub = repo / "data/publications/Doe_SalienceNetwork.yaml"
    text = _text(repo, "data/publications/Doe_SalienceNetwork.yaml")
    text = text.replace('{name: "Hall, Bruce"}', '{name: "Okafor, Brian"}')  # known: fix
    text = text.replace('{name: "Kowalski, Adrian V."}', '{name: "Nguyen, L."}')  # partial
    text = text.replace('{name: "Berg, Andreas"}', '{name: "Nobody, New"}')  # unknown
    pub.write_text(text, encoding="utf-8")
    edu = repo / "data/education.yaml"
    edu.write_text(_text(repo, "data/education.yaml").replace("Richard M. Roe",
                                                               "Richard Roe"))
    # batch: yes; Nguyen, L. -> 1, don't remember; Nobody, New -> add;
    # Roe, Richard -> 1, remember (default yes)
    answers = "y\n1\nn\na\n1\n\n"
    result = runner.invoke(app, ["people", "check", "--root", str(repo)], input=answers)
    assert result.exit_code == 0, result.output
    assert "'Okafor, Brian' in 1 place(s): Doe_SalienceNetwork -> Okafor, Brian L." in result.output
    assert "3 corrected, 1 added, 0 renamed, 0 skipped" in result.output
    text = _text(repo, "data/publications/Doe_SalienceNetwork.yaml")
    assert '"Okafor, Brian"' not in text and "Nguyen, Laura" in text and "Nobody, New" in text
    assert "advisors: [Richard M. Roe]" in _text(repo, "data/education.yaml")
    people = _people(repo)
    assert "Nobody, New" in people
    assert people["Roe, Richard M."].fix == ["Roe, Richard"]  # remembered
    assert people["Nguyen, Laura"].fix == []  # not remembered
    from acad.validate import validate
    left = [i for i in validate(Database.load(Paths(repo))) if "people.yaml" in i.message]
    assert not left, left


def test_check_rename_choice_and_skip(repo):
    pub = repo / "data/publications/Doe_SalienceNetwork.yaml"
    pub.write_text(_text(repo, "data/publications/Doe_SalienceNetwork.yaml").replace(
        '{name: "Berg, Andreas"}', '{name: "Berg, Andreas M."}').replace(
        '{name: "Hall, Bruce"}', '{name: "Stranger, Some"}'), encoding="utf-8")
    # Berg, Andreas M.: make it Berg's spelling (r1), confirm; Stranger: skip
    result = runner.invoke(app, ["people", "check", "--root", str(repo)], input="r1\ny\ns\n")
    assert result.exit_code == 0, result.output
    people = _people(repo)
    assert "Berg, Andreas M." in people and people["Berg, Andreas M."].fix == ["Berg, Andreas"]
    assert "Stranger, Some" not in people
    names = {o.name for o in occurrences(Database.load(Paths(repo)))}
    assert "Berg, Andreas" not in names and "Berg, Andreas M." in names
