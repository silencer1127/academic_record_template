"""`acad init <folder>`: a new record folder, empty or a copy of the example record."""

from __future__ import annotations

import shutil
from pathlib import Path

from acad.assets import asset
from acad.paths import Paths

PROFILE = """\
# Who you are. `name_variants` are how your name appears in author lists ("Last, Given"),
# used to find "me" in every byline.
name: Jane Doe
display_name: Jane A. Doe, Ph.D.
name_variants:
  - Doe, Jane
  - Doe, Jane A.
office_address:
  - 1 Example Street
  - Boston, MA 02114
work_email: jane.doe@example.org
# homepage: https://example.org
# orcid: 0000-0000-0000-0000
"""

PEOPLE = """\
# One entry per person: `name` is the spelling every record uses ("Last, Given Middle", with
# accents). `acad people check` adds people as it finds them; see README "People's names".
#
# - name: Doe, Jane A.
#   fix:                    # wrong or incomplete spellings seen in records; corrected to `name`
#   - Doe, Jane
#   accept:                 # other legitimate names of this person; left as written
#   - Smith, Jane A.
#   not:                    # similar names that are someone else; never asked again
#   - Doe, J. B.
[]
"""

NARRATIVE = """\
// Narrative Report (hand-written, Typst markup). Computed values are available:
//   #numbers.journal, #numbers.conference, #numbers.first_author, #numbers.co_first_author,
//   #numbers.abstracts, #numbers.preprints   (counted from the data)
//   #facts.<name>.value, #facts.<name>.as_of (from data/facts.yaml)
// *bold*, _italic_, #underline[...]. Keep numbers computed or in facts.yaml, never typed.

#underline[Summary]: Write your narrative here.
"""

GITIGNORE = """\
# Generated output (rebuilt with `acad build ...`)
build/

# PDFs and the full-text markdown made from them: large, so kept out of git
files/
*.pdf

# Secrets: contact email
.env

# OS
.DS_Store
"""

ENV = """\
# Copy this file to .env (which git ignores) and fill in the values.
# Contact email sent to Crossref, NCBI and OpenAlex as their usage policies request.
ACAD_CONTACT_EMAIL=
"""


class InitError(Exception):
    pass


def init(folder: Path, example: bool = False) -> list[Path]:
    """Create the record folder; returns the files written. Refuses a folder that has data/."""
    folder = folder.resolve()
    if (folder / "data").exists():
        raise InitError(f"{folder / 'data'} already exists; nothing written")
    folder.mkdir(parents=True, exist_ok=True)
    if example:
        shutil.copytree(asset("example"), folder, dirs_exist_ok=True)
    else:
        for sub in ("data/publications", "data/talks", "cv/harvard"):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        (folder / "data" / "profile.yaml").write_text(PROFILE, encoding="utf-8")
        (folder / "data" / "people.yaml").write_text(PEOPLE, encoding="utf-8")
        (folder / "cv" / "harvard" / "narrative.typ").write_text(NARRATIVE, encoding="utf-8")
        shutil.copyfile(asset("example", "cv", "harvard", "config.yaml"),
                        folder / "cv" / "harvard" / "config.yaml")
    for name, text in ((".gitignore", GITIGNORE), (".env.example", ENV)):
        if not (folder / name).exists():
            (folder / name).write_text(text, encoding="utf-8")

    from acad.schemas import write

    write(Paths(folder))
    return sorted(p for p in folder.rglob("*") if p.is_file())
