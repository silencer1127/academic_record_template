"""Validation of whole databases: the sample fixture must be clean; each break must be caught."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from acad.cli import app
from acad.db import Database
from acad.models.common import Author
from acad.paths import Paths
from acad.validate import validate

SAMPLE = Path(__file__).parent / "fixtures" / "sample"
runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A writable copy of the sample database."""
    dest = tmp_path / "repo"
    shutil.copytree(SAMPLE, dest)
    return dest


def issues_for(root: Path):
    return validate(Database.load(Paths(root)))


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{old!r} not in {path.name}"
    path.write_text(text.replace(old, new))


def test_sample_is_clean():
    issues = issues_for(SAMPLE)
    assert issues == []
    db = Database.load(Paths(SAMPLE))
    assert len(db.publications) == 5 and len(db.talks) == 1
    assert db.profile is not None and db.profile.name == "Jian Doe"
    assert len(db.mentees) == 2


def test_me_and_mentee_detection():
    db = Database.load(Paths(SAMPLE))
    paper = db.publications["Moreau_AttentionHubs"]
    assert [a.name for a in paper.authors if db.is_me(a)] == ["Doe, Jian"]
    assert db.mentee_for(paper.authors[0]).id == "Moreau_Morgan"


def test_cli_validate_sample_passes():
    result = runner.invoke(app, ["validate", "--root", str(SAMPLE)])
    assert result.exit_code == 0, result.output
    assert "0 errors, 0 warnings" in result.output


def test_cli_validate_fails_on_error(repo):
    (repo / "data" / "profile.yaml").unlink()
    result = runner.invoke(app, ["validate", "--root", str(repo)])
    assert result.exit_code == 1
    assert "profile.yaml is missing" in result.output


def test_id_must_match_file_name(repo):
    edit(repo / "data/publications/Doe_PhD2019.yaml", "id: Doe_PhD2019", "id: Doe_PhD2020")
    errs = [i for i in issues_for(repo) if i.level == "error"]
    assert any("must equal the file name" in i.message and i.line == 1 for i in errs)


def test_schema_error_has_line_number(repo):
    edit(repo / "data/publications/Moreau_AttentionHubs.yaml",
         '{name: "Nguyen, Laura"}', '{name: "Nguyen Laura"}')
    errs = [i for i in issues_for(repo) if i.level == "error"]
    assert len(errs) == 1 and errs[0].line == 7 and "exactly one comma" in errs[0].message


def test_yaml_syntax_error_is_reported(repo):
    (repo / "data/publications/Doe_PhD2019.yaml").write_text("id: Doe_PhD2019\ntitle: [unclosed\n")
    errs = [i for i in issues_for(repo) if i.level == "error"]
    assert any("YAML syntax error" in i.message for i in errs)


def test_followed_by_unknown_and_wrong_type(repo):
    path = repo / "data/publications/Doe_EXS2021_SalienceNetwork.yaml"
    edit(path, "followed_by: [Doe_SalienceNetwork]", "followed_by: [Doe_PhD2019, Nobody_Here]")
    text = " | ".join(i.message for i in issues_for(repo))
    assert "'Doe_PhD2019' is a thesis; an abstract can only be followed by" in text
    assert "unknown id 'Nobody_Here'" in text


def test_conference_paper_followed_by_journal_only(repo):
    (repo / "data/publications/Doe_ISBI.yaml").write_text(
        "id: Doe_ISBI\ntype: conference_paper\nstatus: published\ntitle: T\n"
        "authors: [{name: 'Doe, Jian'}]\nproceedings: {name: Proc ISBI}\n"
        "date: {published: 2020}\nfollowed_by: [Doe_SalienceNetwork_bioRxiv]\n")
    text = " | ".join(i.message for i in issues_for(repo))
    assert "a conference_paper can only be followed by journal_article" in text


def test_me_must_be_an_author(repo):
    edit(repo / "data/publications/Doe_PhD2019.yaml", '"Doe, Jian"', '"Lee, Jane"')
    assert any("none of the authors matches" in i.message for i in issues_for(repo))


def test_unlisted_mentee(repo):
    edit(repo / "data/publications/Doe_SalienceNetwork.yaml",
         '{name: "Rossi, Bastien"}', '{name: "Rossi, Bastien", mentee: true}')
    errs = [i for i in issues_for(repo) if "is no mentee's `person`" in i.message]
    assert len(errs) == 1 and errs[0].line == 8


def test_duplicate_doi(repo):
    edit(repo / "data/publications/Moreau_AttentionHubs.yaml",
         "10.5555/hbm.70352", "10.5555/ni.2021.118758")
    assert any("doi 10.5555/ni.2021.118758 is shared" in i.message
               for i in issues_for(repo))


def test_doi_must_be_bare(repo):
    edit(repo / "data/publications/Moreau_AttentionHubs.yaml",
         "doi: 10.5555", "doi: https://doi.org/10.5555")
    assert any("bare identifier" in i.message for i in issues_for(repo))


def test_talk_based_on_and_id_date(repo):
    path = repo / "data/talks/Talk_2021_06_22_EXS.yaml"
    edit(path, "date: 2021-06-22", "date: 2021-06-23")
    edit(path, "based_on: [Doe_EXS2021_SalienceNetwork]", "based_on: [Nobody_Here]")
    issues = issues_for(repo)
    assert any(i.level == "warning" and "differs from date" in i.message for i in issues)
    assert any(i.level == "error" and "unknown publication id" in i.message for i in issues)


def test_section_entry_errors_have_entry_and_line(repo):
    edit(repo / "data/funding.yaml", "start: 2027-04", "start: 2027-13")
    errs = [i for i in issues_for(repo) if i.level == "error"]
    assert len(errs) == 1 and errs[0].message.startswith("entry 2: start:") and errs[0].line


def test_unknown_section_file_warns(repo):
    (repo / "data/grants.yaml").write_text("[]\n")
    assert any(i.level == "warning" and "not a known section" in i.message
               for i in issues_for(repo))


def test_non_ascii_title_warns(repo):
    edit(repo / "data/publications/Doe_PhD2019.yaml", "Network analysis of",
         "Network analysis – of")
    warnings = [i for i in issues_for(repo) if i.level == "warning"]
    assert len(warnings) == 1 and "U+2013" in warnings[0].message and warnings[0].line == 4


def test_is_followed_requires_published_target(repo):
    db = Database.load(Paths(repo))
    abstract = db.publications["Doe_EXS2021_SalienceNetwork"]
    assert db.is_followed(abstract)  # target is published
    edit(repo / "data/publications/Doe_SalienceNetwork.yaml", "status: published",
         "status: submitted")
    db = Database.load(Paths(repo))
    assert not db.is_followed(db.publications["Doe_EXS2021_SalienceNetwork"])
    edit(repo / "data/publications/Doe_EXS2021_SalienceNetwork.yaml",
         "followed_by: [Doe_SalienceNetwork]", "followed_by: [external]")
    db = Database.load(Paths(repo))
    assert db.is_followed(db.publications["Doe_EXS2021_SalienceNetwork"])


def test_files_layout(repo):
    files = repo / "files"
    (files / "Doe_PhD2019").mkdir(parents=True)
    (files / "Doe_PhD2019" / "author.pdf").write_bytes(b"%PDF")
    (files / "Doe_PhD2019" / "supp-2.pdf").write_bytes(b"%PDF")
    (files / "Doe_PhD2019" / "thesis_final.pdf").write_bytes(b"%PDF")
    (files / "Unknown_Thing").mkdir()
    warnings = [i for i in issues_for(repo) if i.level == "warning"]
    names = sorted(i.file.name for i in warnings)
    assert names == ["Unknown_Thing", "thesis_final.pdf"]


def test_mentee_matching_goes_through_people(repo):
    db = Database.load(Paths(repo))
    paper = db.publications["Moreau_AttentionHubs"]
    assert db.mentee_for(paper.authors[0]).id == "Moreau_Morgan"
    # a spelling people.yaml corrects still finds the mentee
    assert db.mentee_for(Author(name="Moreau, Morgan K")).id == "Moreau_Morgan"
    # a likely-but-unresolved spelling does not (validate warns about the name instead)
    assert db.mentee_for(Author(name="Moreau, Morgan")) is None
    assert db.mentee_for(Author(name="Moreau, Marta")) is None
    assert not db.is_me(Author(name="Doe, Jian X."))  # your own name stays exact


def test_name_warnings(repo):
    pub = repo / "data/publications/Doe_SalienceNetwork.yaml"
    edit(pub, '{name: "Rossi, Bastien"}', '{name: "Okafor, Brian"}')
    edit(pub, '{name: "Berg, Andreas"}', '{name: "Nobody, New"}')
    edit(repo / "data/education.yaml", "[Richard M. Roe]", "[Richard Roe]")
    edit(repo / "data/mentees.yaml", "person: Patel, William H.", "person: Patel, William")
    warnings = {i.message: i for i in issues_for(repo) if i.level == "warning"}
    assert "'Okafor, Brian': write 'Okafor, Brian L.' (its spelling in people.yaml)" in warnings
    assert "'Nobody, New' is not in people.yaml (`acad people check` adds the person)" \
        in warnings
    assert ("advisor: 'Richard Roe' is not in people.yaml; may be 'Richard M. Roe' "
            "(`acad people check` resolves it)") in warnings
    mentee = next(i for m, i in warnings.items() if m.startswith("mentee person"))
    assert "may be 'Patel, William H.'" in mentee.message and mentee.line == 3
    assert all(i.level == "warning" for i in issues_for(repo) if "people.yaml" in i.message)


def test_empty_people_file_is_one_warning(repo):
    (repo / "data/people.yaml").write_text("# nobody yet\n")
    msgs = [i.message for i in issues_for(repo) if "people.yaml" in i.message]
    assert msgs == ["people.yaml has no entries yet; `acad people seed` drafts it from the "
                    "records"]


def test_grant_pi_surname(repo):
    path = repo / "data/funding.yaml"
    text = path.read_text()
    path.write_text(text.replace("  role: Principal Investigator\n  start: 2026-07",
                                 "  role: Co-Investigator\n  pi: [Okafor, Zeller]\n"
                                 "  start: 2026-07", 1))
    msgs = [i.message for i in issues_for(repo) if "PI " in i.message]
    assert msgs == ["PI 'Zeller': nobody in people.yaml has this surname (`acad people check` "
                    "adds the person)"]


def test_mentorship_period(repo):
    path = repo / "data/mentees.yaml"
    edit(path, "  start: 2020\n", "  start: 2023\n")  # Patel's mentorship starts after 2021
    msgs = [i.message for i in issues_for(repo) if "mentorship" in i.message]
    assert msgs == ["Patel, William H. is flagged `mentee: true` but the record is from before "
                    "the mentorship of Patel_William started (2023)"]
    # a mentee on a record from the mentorship who is not flagged
    edit(path, "  start: 2023\n", "  start: 2020\n")
    pub = repo / "data/publications/Moreau_AttentionHubs.yaml"
    edit(pub, '{name: "Moreau, Morgan K.", mentee: true}', '{name: "Moreau, Morgan K."}')
    msgs = [i.message for i in issues_for(repo) if "mentorship" in i.message]
    assert len(msgs) == 1 and "is not flagged" in msgs[0]
    edit(pub, '{name: "Moreau, Morgan K."}', '{name: "Moreau, Morgan K.", mentee: false}')
    assert not [i for i in issues_for(repo) if "mentorship" in i.message]  # on purpose
    # the mentee is found under a spelling people.yaml corrects, too
    edit(pub, '{name: "Moreau, Morgan K.", mentee: false}', '{name: "Moreau, Morgan K"}')
    msgs = [i.message for i in issues_for(repo) if "mentorship" in i.message]
    assert len(msgs) == 1 and "looks like your mentee Moreau_Morgan" in msgs[0]


def test_author_pdf_in_abstract_folder_warns(repo):
    folder = repo / "files" / "Doe_EXS2021_SalienceNetwork"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "author.pdf").write_bytes(b"%PDF")
    msgs = [i.message for i in issues_for(repo) if i.file and i.file.name == "author.pdf"]
    assert len(msgs) == 1 and "rename author.pdf" in msgs[0]


def test_people_file_self_check(repo):
    path = repo / "data/people.yaml"
    base = path.read_text()

    def msgs(extra):
        path.write_text(base + extra)
        return [(i.level, i.message) for i in issues_for(repo) if i.file == path]

    assert msgs("") == []
    got = msgs("- name: Doe, Jian\n")
    assert ("error", "'Doe, Jian' has two entries") in got
    got = msgs("- name: Berg, A.\n  fix:\n  - Okafor, Brian\n")
    assert ("error", "'Okafor, Brian' is listed under both 'Okafor, Brian L.' and 'Berg, A.'") \
        in got
    assert any(lv == "warning" and "look like the same person" in m and "'Berg, A.'" in m
               for lv, m in got)
    got = msgs("- name: Rossi, Bastien J.\n")
    assert [m for _, m in got] == [
        "'Rossi, Bastien' and 'Rossi, Bastien J.' look like the same person: merge them "
        "(`acad people rename \"Rossi, Bastien J.\" \"Rossi, Bastien\"`), or add "
        "`not: [\"Rossi, Bastien J.\"]` to 'Rossi, Bastien' if they are two people"]
    assert msgs("- name: Rossi, Bastien J.\n  not:\n  - Rossi, Bastien\n") == []
    got = msgs("- name: Smith, Ann\n  fix:\n  - Smith, Ann\n")
    assert ("error", "'Smith, Ann' lists its own name under fix/accept") in got
