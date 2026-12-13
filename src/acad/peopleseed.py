"""`acad people seed`: the one-time draft of data/people.yaml from the names in the records.

1. `acad people seed` groups the spellings in the records into people (names that could be the
   same person, `people.similar`), picks the best spelling of each, and writes a review sheet,
   build/people/seed.yaml, in the format of people.yaml. It holds only the people spelled more
   than one way, plus single names that look odd; the ones that need a decision come first,
   marked CHECK.
2. You edit the sheet: change a `name`, move a spelling between `fix`, `accept` and `not`, or
   split an entry into two people.
3. `acad people seed --apply` checks the sheet and shows what would change (report:
   build/reports/people-seed.md); `--apply --write` writes data/people.yaml (the sheet's people
   plus everyone else in the records, one spelling each) and corrects the records.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from acad import yamlio
from acad.db import Database
from acad.models.person import Person
from acad.people import (
    FIXABLE,
    Occurrence,
    People,
    compact,
    parts,
    people_path,
    rewrite,
    similar,
    sort_key,
    spelling_index,
    write_people,
)

SHEET = Path("build") / "people" / "seed.yaml"
REPORT = Path("build") / "reports" / "people-seed.md"

# A given-name word as people write it: "Brian", "Jean-Pierre", "O'Neil", "L.", "J.-P.", "C"
_L = r"[^\W\d_]"  # a letter, accents included
_WORD = re.compile(rf"^{_L}\.(?:-?{_L}\.)*$|^{_L}$|^{_L}[^\W\d_'’]*(?:[-'’]{_L}+)*$")


class SeedError(Exception):
    pass


# ---------------------------------------------------------------------------------------------
# Grouping and choosing
# ---------------------------------------------------------------------------------------------


def clean(name: str) -> bool:
    """Every word looks like a name or an initial ('Roe, Richard M.q' does not)."""
    last, _, given = name.partition(",")
    words = given.split()
    return bool(last.strip()) and bool(words) and all(_WORD.match(w) for w in words)


def quality(name: str, count: int) -> tuple:
    """Higher is a better form of a name: well formed, most information (full given names count
    double, then surname words), most records."""
    surname, given = parts(name)
    return (clean(name), sum(2 if len(w) > 1 else 1 for w in given) + len(surname), count)


def form_quality(name: str, count: int) -> tuple:
    """Among spellings that differ only in accents/punctuation: well formed, accents kept,
    initials with periods, then most records ('Müller, Jürgen' over 'Muller, Jurgen')."""
    raw = name.partition(",")[2].split()
    return (
        clean(name),
        name != name.encode("ascii", "ignore").decode(),
        all(w.endswith(".") for w in raw if len(w.rstrip(".")) == 1),
        count,
    )


def best(group: list[str], count: dict[str, int]) -> str:
    """The canonical spelling: the best name, written in its best form."""
    forms: dict[str, list[str]] = defaultdict(list)
    for s in group:
        forms[compact(s)].append(s)

    def score(key: str) -> tuple:
        top = max(forms[key], key=lambda s: quality(s, count[s]))
        return quality(top, sum(count[s] for s in forms[key]))

    chosen = forms[max(forms, key=score)]
    return max(chosen, key=lambda s: form_quality(s, count[s]))


def groups(spellings: list[str]) -> list[list[str]]:
    """Spellings that could be one person, joined transitively (Doe, Jane ~ Jane A. ~
    Jane E.)."""
    parent = {s: s for s in spellings}

    def root(s: str) -> str:
        while parent[s] != s:
            parent[s] = parent[parent[s]]
            s = parent[s]
        return s

    for i, a in enumerate(spellings):
        for b in spellings[i + 1:]:
            if compact(a) == compact(b) or similar(a, b):
                parent[root(a)] = root(b)
    out: dict[str, list[str]] = defaultdict(list)
    for s in spellings:
        out[root(s)].append(s)
    return list(out.values())


def _initials_fit(short: list[str], full: list[str]) -> bool:
    """`short`'s given words appear in `full` in order, each whole or as its initial
    ('J. Eugenio' in 'Juan Eugenio'; 'Brian' in 'Brian L.'; not 'Brian E.' in 'Brian L.')."""
    i = 0
    for w in short:
        while i < len(full) and not (full[i] == w or (len(w) == 1 and full[i][0] == w)):
            i += 1
        if i == len(full):
            return False
        i += 1
    return True


def why_check(other: str, canonical: str) -> str | None:
    """Why `other` should not be corrected to `canonical` without a look, or None if it is
    plainly the same name (accents/punctuation, or fewer middle names/initials)."""
    if compact(other) == compact(canonical):
        return None
    (s1, g1), (s2, g2) = parts(other), parts(canonical)
    if "".join(s1) != "".join(s2):
        return f"surname differs: {other} / {canonical}"
    if _initials_fit(g1, g2):
        return None
    return f"given names differ: {other} / {canonical}"


@dataclass
class Draft:
    name: str
    count: int
    fix: list[tuple[str, int]] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)


def draft(db: Database) -> tuple[list[Draft], list[str]]:
    """(people spelled more than one way or looking odd, everyone else's single spelling)."""
    seen = {s: o for s, o in spelling_index(db).items() if "," in s}
    count = {s: len({o.record for o in occ}) for s, occ in seen.items()}
    multi, single = [], []
    for group in groups(sorted(seen, key=sort_key)):
        top = best(group, count)
        if len(group) == 1 and clean(top):
            single.append(top)
            continue
        d = Draft(top, count[top])
        if not clean(top):
            d.checks.append(f"odd spelling: {top}")
        for s in sorted(group, key=lambda s: -count[s]):
            if s != top:
                d.fix.append((s, count[s]))
                reason = why_check(s, top)
                if reason:
                    d.checks.append(reason)
        multi.append(d)
    multi.sort(key=lambda d: (not d.checks, sort_key(d.name)))
    return multi, single


# ---------------------------------------------------------------------------------------------
# The sheet
# ---------------------------------------------------------------------------------------------

SHEET_HEADER = """\
# Review sheet for data/people.yaml, written by `acad people seed` on {date}.
#
# Each entry is one person. `name` is the spelling every record will use; each spelling under
# `fix` will be corrected to it. The numbers are how many records use a spelling.
# The {checks} entries marked CHECK need your decision; the {ok} after them only add a missing
# middle name/initial or fix accents and punctuation: skim them.
#
# You can:
#   - change `name` (type it, or copy a spelling from `fix`);
#   - move a spelling to `accept:` (another real name of this person: kept as written);
#   - split: cut a spelling out and make it its own entry ("- name: ..."); add
#     `not: ["the other name"]` to both entries so the tool stops asking;
#   - delete an entry: its spellings then become separate people.
# In [ ] lists each name needs quotes; one per line with "- " needs none.
# Everyone in the records not listed here ({single} people, one spelling each) is added as is.
# Then: `uv run acad people seed --apply` (preview), `--apply --write` (write).

"""


def write_sheet(db: Database, out: Path) -> tuple[int, int, int]:
    multi, single = draft(db)
    seq = CommentedSeq()
    column = 4 + max((len(s) + 8 for d in multi for s in (d.name, *(f for f, _ in d.fix))),
                     default=30)
    for i, d in enumerate(multi):
        entry = CommentedMap()
        entry["name"] = d.name
        entry.yaml_add_eol_comment(f"# {d.count}", "name", column=column)
        if d.fix:
            fixes = CommentedSeq(s for s, _ in d.fix)
            for j, (_, n) in enumerate(d.fix):
                fixes.yaml_add_eol_comment(f"# {n}", j, column=column)
            entry["fix"] = fixes
        seq.append(entry)
        if d.checks:
            seq.yaml_set_comment_before_after_key(
                i, before="\n".join(f"CHECK: {c}" for c in d.checks))
    checks = sum(1 for d in multi if d.checks)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = SHEET_HEADER.format(date=dt.date.today().isoformat(), checks=checks,
                               ok=len(multi) - checks, single=len(single))
    out.write_text(text + yamlio.dumps(seq, flush=True), encoding="utf-8")
    return checks, len(multi) - checks, len(single)


# ---------------------------------------------------------------------------------------------
# Applying the sheet
# ---------------------------------------------------------------------------------------------


@dataclass
class Plan:
    persons: list[Person]
    changes: list[tuple[Occurrence, str]]
    added: list[str]  # people added with their single spelling
    skipped: list[Occurrence] = field(default_factory=list)  # not "Last, Given": left for you


def read_sheet(path: Path) -> list[Person]:
    if not path.exists():
        raise SeedError(f"{path} not found; run `acad people seed` first")
    data = yamlio.load(path)
    persons, problems = [], []
    for i, item in enumerate(data or []):
        try:
            persons.append(Person.model_validate(item))
        except ValidationError as exc:
            line = yamlio.line_of(data, [i])
            for err in exc.errors():
                problems.append(f"{path.name}:{line}: {err['msg'].removeprefix('Value error, ')}")
    owner: dict[str, str] = {}
    for p in persons:
        for s in p.spellings():
            if s in owner and owner[s] != p.name:
                problems.append(f"{s!r} is listed under both {owner[s]!r} and {p.name!r}")
            owner[s] = p.name
    if problems:
        raise SeedError("\n".join(problems))
    return persons


def plan(db: Database, sheet: list[Person]) -> Plan:
    """What --apply would do: everyone in the records gets an entry; spellings in a `fix` list
    or differing only in accents/punctuation are corrected."""
    seen = spelling_index(db)
    skipped = [o for s, occ in seen.items() if "," not in s for o in occ]
    seen = {s: o for s, o in seen.items() if "," in s}
    people = People(sheet)
    persons, added, problems = list(sheet), [], []
    for s in sorted(seen, key=sort_key):
        m = people.match(s)
        if m.kind == "partial":
            problems.append(f"{s!r} is in no entry but may be "
                            + " | ".join(repr(p.name) for p in m.candidates)
                            + ": add it to that entry (fix/accept), or as its own entry with "
                              "`not`")
        elif m.kind == "none":
            persons.append(Person(name=s))
            added.append(s)
    if problems:
        raise SeedError("\n".join(problems))
    final = People(persons)
    changes = []
    for s, occs in seen.items():
        m = final.match(s)
        if m.kind in FIXABLE and m.correction:
            changes += [(o, m.correction) for o in occs]
    changes.sort(key=lambda c: (c[0].record, c[0].field))
    return Plan(persons, changes, added, skipped)


def report(p: Plan, out: Path, written: bool) -> Path:
    lines = ["# People's names: seed\n",
             f"{len(p.persons)} people; {len(p.changes)} names corrected in "
             f"{len({o.record for o, _ in p.changes})} records"
             + ("." if written else " (preview: nothing written; add --write).") + "\n",
             "To undo after --write: `git restore data/` (before committing).\n",
             "| Record | Field | Was | Now |", "|---|---|---|---|"]
    for o, new in p.changes:
        lines.append(f"| {o.record} | {o.field} | {o.name} | {new} |")
    if p.skipped:
        lines += ["", "## Not in \"Last, Given\" form (left as is; write them \"Last, Given\")",
                  ""]
        lines += [f"- {o.record} {o.field}: {o.name}" for o in p.skipped]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def apply(db: Database, p: Plan) -> list[Path]:
    """Write data/people.yaml and correct the records."""
    write_people(db.paths, p.persons)
    return rewrite(db, p.changes)


def ensure_empty(db: Database) -> None:
    if db.section("people.yaml"):
        raise SeedError(f"{people_path(db.paths)} already has entries: seeding is for the "
                        "first time only")
