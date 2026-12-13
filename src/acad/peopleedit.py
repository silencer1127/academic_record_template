"""Changing people: `acad people rename` and `acad people check`.

rename  changes a person's spelling in data/people.yaml and in every record and section file
        that writes it (the old spelling is kept under `fix`, so it is corrected if it comes
        back); renaming to another person's name merges the two.
check   walks through every name problem `acad validate` warns about and lets you choose:
        correct the records, add the person, make the name the person's new spelling (rename),
        type the spelling, or skip. Each choice is written at once.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from acad.db import Database
from acad.models.person import Person, check_last_given
from acad.people import (
    Match,
    Occurrence,
    add_alias,
    add_persons,
    compact,
    drop_alias,
    edit_people,
    entry_of,
    first_last,
    occurrences,
    rewrite,
    sort_key,
)


class PeopleError(Exception):
    pass


# ---------------------------------------------------------------------------------------------
# rename
# ---------------------------------------------------------------------------------------------


@dataclass
class Rename:
    old: Person
    new: str
    into: Person | None  # merging into this existing person
    remember: bool  # keep the old spelling under `fix`
    changes: list[tuple[Occurrence, str]]


def plan_rename(db: Database, old: str, new: str, remember: bool = True) -> Rename:
    people = db.people
    person = people.get(old)
    if person is None:
        m = people.match(old)
        hint = f" (did you mean {m.person.name!r}?)" if m.person else ""
        raise PeopleError(f"{old!r} is not a name in people.yaml{hint}")
    try:
        check_last_given(new)
    except ValueError as exc:
        raise PeopleError(str(exc)) from exc
    if new == old:
        raise PeopleError("the new name is the same as the old one")
    into = people.get(new)
    if into is None:
        m = people.match(new)
        if m.person is not None and m.person is not person:
            raise PeopleError(f"{new!r} is a known spelling of {m.person.name!r}; rename to "
                              f"{m.person.name!r} to merge the two people")
    target = into.name if into else new
    old_surname = compact(old.split(",")[0])
    surname_shared = sum(1 for p in people.persons
                         if compact(p.name.split(",")[0]) == old_surname) > 1
    changes = []
    for occ in occurrences(db, sections=True):
        if occ.form == "surname":
            if (compact(occ.key) == old_surname and not surname_shared
                    and occ.written(target) != occ.name):
                changes.append((occ, target))
        elif occ.key not in person.accept and people.canonical(occ.key) == person.name:
            if occ.written(target) != occ.name:
                changes.append((occ, target))
    changes.sort(key=lambda c: (c[0].record, c[0].field))
    return Rename(person, new, into, remember, changes)


def apply_rename(db: Database, r: Rename) -> None:
    def change(data: Any) -> None:
        entry = entry_of(data, r.old.name)
        if r.into is not None:  # merge: the old entry's spellings move to the other person
            target = entry_of(data, r.into.name)
            data.remove(entry)
            for alias in ([r.old.name] if r.remember else []) + r.old.fix:
                add_alias(target, "fix", alias)
            for alias in r.old.accept:
                add_alias(target, "accept", alias)
            for alias in r.old.not_:
                if alias != r.into.name:
                    add_alias(target, "not", alias)
            if "not" in target and r.old.name in target["not"]:
                target["not"].remove(r.old.name)
                if not target["not"]:
                    del target["not"]
        else:
            entry["name"] = r.new
            drop_alias(entry, r.new)
            if r.remember:
                add_alias(entry, "fix", r.old.name)

    edit_people(db.paths, change)
    rewrite(db, r.changes)


# ---------------------------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------------------------


@dataclass
class Problem:
    key: str  # the name as "Last, Given" (a surname for grant PIs)
    match: Match | None  # None for a surname
    occs: list[Occurrence] = field(default_factory=list)

    @property
    def records(self) -> list[str]:
        return sorted({o.record for o in self.occs})

    @property
    def correction(self) -> str | None:
        return self.match.correction if self.match else None


def problems(db: Database) -> list[Problem]:
    """Every name that is not one spelling in people.yaml, grouped by name. A "Last, Given"
    field written without a comma is read the other way round ('Richard Roe')."""
    people = db.people
    surnames = {compact(p.name.split(",")[0]) for p in people.persons}
    found: dict[str, Problem] = {}
    for occ in occurrences(db, sections=True):
        if occ.form == "surname":
            if compact(occ.key) not in surnames:
                found.setdefault(f"PI {occ.key}", Problem(occ.key, None)).occs.append(occ)
            continue
        key = occ.key
        if "," not in key:
            key = people.flip(key)
            occ.key = key
        m = people.match(key)
        if m.ok and occ.written(m.person.name if m.person else key) == occ.name:
            continue
        if m.ok and m.person is not None:  # right person, wrong form ("Richard Roe")
            m = Match(key, "cosmetic", m.person)
        found.setdefault(key, Problem(key, m)).occs.append(occ)
    return sorted(found.values(), key=lambda p: (p.match is None, sort_key(p.key)))


def correct(db: Database, problem: Problem, canonical: str) -> int:
    """Write `canonical` wherever this problem's name is written; returns how many places."""
    changes = [(o, canonical) for o in problem.occs if o.written(canonical) != o.name]
    rewrite(db, changes)
    return len(changes)


def remember_by_default(name: str, canonical: str) -> bool:
    """Keep a corrected spelling under `fix`? Yes for a shorter or accent-less form of the
    name (Crossref will print it again); no for a typo."""
    from acad.peopleseed import why_check

    return why_check(name, canonical) is None


Ask = Callable[[str, str], str]  # (question, default) -> answer
Say = Callable[[str], None]


def _counts(db: Database) -> dict[str, int]:
    records: dict[str, set[str]] = defaultdict(set)
    for o in occurrences(db, sections=True):
        records[db.people.canonical(o.key)].add(o.record)
    return {k: len(v) for k, v in records.items()}


def describe(problem: Problem, limit: int = 4) -> str:
    recs = problem.records
    more = f" (+{len(recs) - limit})" if len(recs) > limit else ""
    places = ", ".join(recs[:limit]) + more
    shown = sorted({o.name for o in problem.occs})
    return f"{' / '.join(repr(s) for s in shown)} in {len(recs)} place(s): {places}"


def run_check(db_load: Callable[[], Database], ask: Ask, say: Say) -> dict[str, int]:
    """The interactive loop. Returns counts of what was done."""
    done = {"corrected": 0, "added": 0, "renamed": 0, "skipped": 0}
    db = db_load()
    fixable = [p for p in problems(db) if p.correction]
    if fixable:
        say(f"{len(fixable)} name(s) that people.yaml already knows how to write:")
        for p in fixable:
            say(f"  {describe(p, 2)} -> {p.correction}")
        if ask("Correct them all?", "y").lower().startswith("y"):
            for p in fixable:
                correct(db, p, p.correction)
                done["corrected"] += 1
                db = db_load()
            say("  corrected")
            skipped: set[str] = set()
        else:
            done["skipped"] += len(fixable)
            skipped = {p.key for p in fixable}
    else:
        skipped = set()

    while True:
        todo = [p for p in problems(db) if p.key not in skipped and not p.correction]
        if not todo:
            break
        p = todo[0]
        say("")
        result = _one(db, p, ask, say, len(todo))
        if result == "quit":
            break
        if result == "skip":
            skipped.add(p.key)
            done["skipped"] += 1
        else:
            done[result] += 1
        db = db_load()
    return done


def _one(db: Database, p: Problem, ask: Ask, say: Say, left: int) -> str:
    if p.match is None:  # a grant PI's surname nobody in people.yaml has
        say(f"[{left} left] grant PI {p.key!r}: nobody in people.yaml has this surname "
            f"({describe(p)})")
        answer = ask("Type the person's full name \"Last, Given\" to add them, s skip, "
                     "q quit", "s")
        if answer in ("s", "q"):
            return {"s": "skip", "q": "quit"}[answer]
        try:
            check_last_given(answer)
        except ValueError as exc:
            say(f"  {exc}")
            return "skip"
        add_persons(db.paths, [Person(name=answer)])
        say(f"  added {answer}")
        return "added"

    m = p.match
    counts = _counts(db)
    say(f"[{left} left] {describe(p)}")
    say("  not in people.yaml" + ("; may be:" if m.candidates else " (a new person?)"))
    for i, c in enumerate(m.candidates, 1):
        say(f"  {i:>6}  {c.name}  ({counts.get(c.name, 0)} place(s))")
    n = len(m.candidates)
    if n:
        say(f"  {'1' if n == 1 else f'1-{n}':>6}  correct the record(s) to that person")
        say(f"  {'r1' if n == 1 else f'r1-r{n}':>6}  make {p.key!r} that person's spelling "
            "(all their records follow)")
    say(f"  {'a':>6}  add as a new person")
    say(f"  {'e':>6}  type the spelling")
    say(f"  {'s':>6}  skip      q  quit")
    answer = ask("  Choice", "1" if m.candidates else "a").strip()

    if answer == "q":
        return "quit"
    if answer == "s":
        return "skip"
    if answer == "a":
        person = Person.model_validate({"name": p.key, "not": [c.name for c in m.candidates]})
        add_persons(db.paths, [person])
        # fields that write "First Last" or lacked the comma are written in their form
        correct(db, p, p.key)
        say(f"  added {p.key}" + (f" (not {', '.join(c.name for c in m.candidates)})"
                                  if m.candidates else ""))
        return "added"
    if answer == "e":
        typed = ask("  Spelling (\"Last, Given\")", p.key).strip()
        try:
            check_last_given(typed)
        except ValueError as exc:
            say(f"  {exc}")
            return "skip"
        tm = db.people.match(typed)
        if tm.person is not None:
            return _correct_to(db, p, tm.person.name, ask, say)
        add_persons(db.paths, [Person(name=typed)])
        correct(db, p, typed)
        say(f"  added {typed} and wrote it in {len(p.records)} place(s)")
        return "added"
    if answer.startswith("r") and answer[1:].isdigit() and m.candidates:
        k = int(answer[1:])
        if not 1 <= k <= len(m.candidates):
            say("  no such choice")
            return "skip"
        cand = m.candidates[k - 1]
        r = plan_rename(db, cand.name, p.key)
        say(f"  {cand.name} -> {p.key}: {len(r.changes)} place(s) change")
        if not ask("  Go ahead?", "y").lower().startswith("y"):
            return "skip"
        apply_rename(db, r)
        db2 = Database.load(db.paths)
        fresh = next((q for q in problems(db2) if q.key == p.key), None)
        if fresh is not None and fresh.correction:  # e.g. a "First Last" form left
            correct(db2, fresh, fresh.correction)
        return "renamed"
    if answer.isdigit() and m.candidates and 1 <= int(answer) <= len(m.candidates):
        return _correct_to(db, p, m.candidates[int(answer) - 1].name, ask, say)
    say("  not a choice; skipped")
    return "skip"


def _correct_to(db: Database, p: Problem, canonical: str, ask: Ask, say: Say) -> str:
    n = correct(db, p, canonical)
    shown = first_last(canonical) if all(o.form == "first_last" for o in p.occs) else canonical
    say(f"  wrote {shown} in {n} place(s)")
    default = "y" if remember_by_default(p.key, canonical) else "n"
    if p.key != canonical and ask(f"  Remember {p.key!r} as a spelling to correct to "
                                  f"{canonical!r} next time?", default).lower().startswith("y"):
        edit_people(db.paths, lambda data: add_alias(entry_of(data, canonical), "fix", p.key))
    return "corrected"
