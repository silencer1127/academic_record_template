"""People's names (data/people.yaml): matching a name against the file, sorting the file, and
finding every person's name in the records.

How a "Last, Given" name matches:

    exact     it is someone's `name`                      nothing to do
    accepted  it is in someone's `accept` list            nothing to do
    fix       it is in someone's `fix` list               correct it to that `name`
    cosmetic  only accents, case, spaces or punctuation   correct it to that `name`
              differ from one person ('Muller, Jurgen')
    partial   probably someone in the file (middle name   you choose
              missing, initial, nickname, near-spelling)
    none      nobody like it                              add the person
"""

from __future__ import annotations

import difflib
import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from unidecode import unidecode

from acad import yamlio
from acad.models.common import first_last
from acad.models.person import Person

__all__ = ["first_last"]  # re-exported

if TYPE_CHECKING:
    from acad.db import Database
    from acad.paths import Paths

PEOPLE_FILE = "people.yaml"

MatchKind = Literal["exact", "accepted", "fix", "cosmetic", "partial", "none"]
OK_KINDS = ("exact", "accepted")  # nothing to do
FIXABLE = ("fix", "cosmetic")  # one known person: the tool can correct the record itself

# Short forms of given names that can't be told by a common beginning (Dan/Daniel is found
# without this list). Each group is one name.
NICKNAMES = [
    {"nicholas", "nick", "nicky"}, {"william", "bill", "will", "billy", "liam"},
    {"robert", "bob", "rob", "bobby"}, {"richard", "rick", "dick", "rich"},
    {"james", "jim", "jimmy"}, {"elizabeth", "liz", "beth", "betty", "eliza"},
    {"margaret", "peggy", "maggie", "meg"}, {"katherine", "catherine", "kate", "kathy", "cathy"},
    {"edward", "ted", "ed", "ned"}, {"anthony", "tony"}, {"charles", "chuck", "charlie"},
    {"john", "jack"}, {"thomas", "tom"}, {"joseph", "joe"}, {"michael", "mike"},
    {"steven", "stephen", "steve"}, {"jeffrey", "geoffrey", "jeff"}, {"susan", "sue"},
    {"patricia", "pat", "patty"}, {"jennifer", "jen", "jenny"}, {"rebecca", "becky"},
    {"theodore", "ted", "theo"}, {"henry", "hank"}, {"lawrence", "larry"},
    {"alexandra", "sasha"}, {"alexander", "sasha", "sandy"},
]
_NICK: dict[str, set[int]] = defaultdict(set)
for _i, _group in enumerate(NICKNAMES):
    for _n in _group:
        _NICK[_n].add(_i)


# ---------------------------------------------------------------------------------------------
# Comparing names
# ---------------------------------------------------------------------------------------------


def ascii_key(text: str) -> str:
    """Lower case without accents: 'Müller' -> 'muller'."""
    return unidecode(text).lower()


def compact(name: str) -> str:
    """Letters, digits and the comma only: names equal here differ only in accents, case,
    spaces, periods, hyphens or apostrophes ('Van Dyke, Anna' = 'VanDyke, Anna')."""
    return re.sub(r"[^a-z0-9,]", "", ascii_key(name))


def parts(name: str) -> tuple[list[str], list[str]]:
    """(surname words, given-name words), lower case ASCII: 'Garcia-Lopez, Ana M.' ->
    (['garcia', 'lopez'], ['ana', 'm'])."""
    last, _, given = name.partition(",")
    return re.findall(r"[a-z0-9]+", ascii_key(last)), re.findall(r"[a-z0-9]+", ascii_key(given))


def _same_given_word(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) == 1 or len(b) == 1:  # an initial
        return a[0] == b[0]
    if _NICK.get(a, set()) & _NICK.get(b, set()):
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 3 and long_.startswith(short)  # Dan/Daniel, Alex/Alexander


def _given_compatible(g1: list[str], g2: list[str]) -> bool:
    """First given names agree (initials, nicknames allowed), or the two share a whole given
    name in any position ('J. Eugenio' / 'Juan Eugenio' / 'Eugenio J.')."""
    if not g1 or not g2:
        return False
    if _same_given_word(g1[0], g2[0]):
        return True
    return bool({w for w in g1 if len(w) > 1} & {w for w in g2 if len(w) > 1})


def _surname_compatible(s1: list[str], s2: list[str]) -> bool:
    """Same surname, one part of a double surname ('Garcia' / 'Garcia-Lopez'), or a near
    spelling ('Novak' / 'Novakk')."""
    k1, k2 = "".join(s1), "".join(s2)
    if not k1 or not k2:
        return False
    if k1 == k2:
        return True
    if {w for w in s1 if len(w) >= 3} & {w for w in s2 if len(w) >= 3}:
        return True
    return min(len(k1), len(k2)) >= 4 and difflib.SequenceMatcher(None, k1, k2).ratio() >= 0.85


def similar(a: str, b: str) -> bool:
    """Could these two "Last, Given" names be the same person?"""
    (s1, g1), (s2, g2) = parts(a), parts(b)
    return _surname_compatible(s1, s2) and _given_compatible(g1, g2)


def closeness(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, compact(a), compact(b)).ratio()


def sort_key(name: str) -> tuple[str, str, str]:
    """Surname, then given names, accents and punctuation ignored: 'Müller' sorts as 'Muller',
    'Mac Donald' next to 'MacDonald'."""
    last, _, given = name.partition(",")
    return (re.sub(r"[^a-z0-9]", "", ascii_key(last)),
            re.sub(r"[^a-z0-9 ]", "", ascii_key(given)).strip(), name)


# ---------------------------------------------------------------------------------------------
# Matching against the file
# ---------------------------------------------------------------------------------------------


@dataclass
class Match:
    name: str
    kind: MatchKind
    person: Person | None = None  # exact, accepted, fix, cosmetic: the one person it is
    candidates: list[Person] = field(default_factory=list)  # partial: most likely first

    @property
    def ok(self) -> bool:
        return self.kind in OK_KINDS

    @property
    def correction(self) -> str | None:
        """The spelling the record should use, when the tool can correct it alone."""
        return self.person.name if self.kind in FIXABLE and self.person else None


class People:
    """The people file, indexed for matching."""

    def __init__(self, persons: list[Person]) -> None:
        self.persons = persons
        self._exact: dict[str, tuple[Person, MatchKind]] = {}
        self._compact: dict[str, list[Person]] = defaultdict(list)
        for p in persons:
            for spelling, kind in ((p.name, "exact"), *((s, "accepted") for s in p.accept),
                                   *((s, "fix") for s in p.fix)):
                self._exact.setdefault(spelling, (p, kind))  # type: ignore[arg-type]
                if p not in self._compact[compact(spelling)]:
                    self._compact[compact(spelling)].append(p)

    @classmethod
    def from_db(cls, db: Database) -> People:
        return cls(db.section(PEOPLE_FILE))

    def get(self, name: str) -> Person | None:
        """The person whose canonical name this is."""
        hit = self._exact.get(name)
        return hit[0] if hit and hit[1] == "exact" else None

    def canonical(self, name: str) -> str:
        """The person's one spelling when the file knows who this is (exact, accepted, fix,
        cosmetic); else the name unchanged."""
        m = self.match(name)
        return m.person.name if m.person is not None else name

    def flip(self, name: str) -> str:
        """A "First Last" name as "Last, First", choosing the split the file knows:
        'Jane A. Doe' -> 'Doe, Jane A.', 'Van Dyke Anna'... A name with a comma is
        returned as is. Unknown names split before the last word."""
        if "," in name:
            return name
        words = name.split()
        if len(words) < 2:
            return name
        options = [f"{' '.join(words[k:])}, {' '.join(words[:k])}" for k in range(1, len(words))]
        rank = {"exact": 0, "accepted": 0, "fix": 1, "cosmetic": 1, "partial": 2, "none": 3}
        best = min(options, key=lambda o: (rank[self.match(o).kind], o != options[-1]))
        return best

    def _excluded(self, person: Person, name: str) -> bool:
        return compact(name) in {compact(n) for n in person.not_}

    def match(self, name: str) -> Match:
        hit = self._exact.get(name)
        if hit:
            return Match(name, hit[1], hit[0])
        if "," not in name:
            return Match(name, "none")
        same = [p for p in self._compact.get(compact(name), []) if not self._excluded(p, name)]
        if len(same) == 1:
            return Match(name, "cosmetic", same[0])
        found = list(same)
        for p in self.persons:
            if p not in found and not self._excluded(p, name) and any(
                    similar(name, s) for s in p.spellings()):
                found.append(p)
        if not found:
            return Match(name, "none")
        found.sort(key=lambda p: -max(closeness(name, s) for s in p.spellings()))
        return Match(name, "partial", candidates=found)


# ---------------------------------------------------------------------------------------------
# Names in the records
# ---------------------------------------------------------------------------------------------


NameForm = Literal["last_given", "first_last", "surname"]


@dataclass
class Occurrence:
    """One person's name somewhere in the records or section files."""

    name: str  # as written
    record: str  # record id, or the section file name
    field: str  # e.g. "authors[3]", "thesis.committee[1]", "entry 2: mentors[1]"
    file: Path | None
    line: int | None
    loc: tuple[int | str, ...] = ()  # path of the value inside the YAML
    form: NameForm = "last_given"  # how the field writes names
    key: str = ""  # the name as "Last, Given" (a surname for `surname` fields)

    def __post_init__(self) -> None:
        if not self.key:
            self.key = self.name

    def written(self, canonical: str) -> str:
        """How this field writes the person whose spelling is `canonical`."""
        if self.form == "first_last":
            return first_last(canonical)
        if self.form == "surname":
            return canonical.split(",")[0].strip()
        return canonical


def occurrences(db: Database, sections: bool = False) -> Iterator[Occurrence]:
    """Every person's name in the records (group authors left out). With `sections`, also
    mentees' `person`, education advisors and training mentors ("First Last", `key` flipped
    through people.yaml) and grant PIs (surnames)."""
    for pub in db.publications.values():
        src = db.sources.get(pub.id)

        def occ(name: str, label: str, *loc: int | str, _id: str = pub.id,
                _src: Path | None = src) -> Occurrence:
            return Occurrence(name, _id, label, _src, db.line(_id, *loc), loc)

        for i, a in enumerate(pub.authors):
            if not a.group:
                yield occ(a.name, f"authors[{i + 1}]", "authors", i, "name")
        for i, a in enumerate(pub.editors):
            if not a.group:
                yield occ(a.name, f"editors[{i + 1}]", "editors", i, "name")
        for j, c in enumerate(pub.commentaries):
            for i, a in enumerate(c.authors):
                if not a.group:
                    yield occ(a.name, f"commentaries[{j + 1}].authors[{i + 1}]",
                              "commentaries", j, "authors", i, "name")
        if pub.presenter:
            yield occ(pub.presenter, "presenter", "presenter")
        if pub.thesis:
            for key in ("advisors", "committee"):
                for i, n in enumerate(getattr(pub.thesis, key)):
                    yield occ(n, f"thesis.{key}[{i + 1}]", "thesis", key, i)
    if not sections:
        return
    fields: list[tuple[str, str, NameForm]] = [
        ("mentees.yaml", "person", "last_given"), ("education.yaml", "advisors", "first_last"),
        ("training.yaml", "mentors", "first_last"), ("funding.yaml", "pi", "surname")]
    for filename, field_name, form in fields:
        path = db.paths.data / filename
        for i, entry in enumerate(db.section(filename)):
            values = getattr(entry, field_name)
            listed = isinstance(values, list)
            for j, name in enumerate(values if listed else [values]):
                loc = (i, field_name, j) if listed else (i, field_name)
                label = f"entry {i + 1}: {field_name}" + (f"[{j + 1}]" if listed else "")
                key = db.people.flip(name) if form == "first_last" else name
                yield Occurrence(name, filename, label, path, db.line(filename, *loc), loc,
                                 form, key)


def spelling_index(db: Database) -> dict[str, list[Occurrence]]:
    """Name as written -> where it is written."""
    out: dict[str, list[Occurrence]] = defaultdict(list)
    for o in occurrences(db):
        out[o.name].append(o)
    return out


def show(db: Database, query: str, all_records: bool = False) -> list[str]:
    """`acad people show`: the people whose name contains `query`, each spelling of them found
    in the records with how many records use it, and matching spellings nobody owns yet."""
    people = People.from_db(db)
    seen = spelling_index(db)
    q = ascii_key(query).strip()
    lines: list[str] = []

    if "," in query:
        m = people.match(query.strip())
        how = {
            "exact": "is the name of a person in people.yaml",
            "accepted": f"is an accepted name of {m.person.name if m.person else ''}",
            "fix": f"is a listed wrong spelling of {m.person.name if m.person else ''}",
            "cosmetic": f"differs only in accents/punctuation from "
                        f"{m.person.name if m.person else ''}",
            "partial": "may be " + " | ".join(p.name for p in m.candidates),
            "none": "matches nobody in people.yaml",
        }[m.kind]
        lines += [f"{query.strip()!r} {how}", ""]

    by_person: dict[int, list[tuple[str, Match]]] = defaultdict(list)
    orphans: list[tuple[str, Match]] = []
    for spelling in seen:
        m = people.match(spelling)
        if m.person is not None:
            by_person[id(m.person)].append((spelling, m))
        else:
            for p in m.candidates:
                by_person[id(p)].append((spelling, m))
            if q in ascii_key(spelling):
                orphans.append((spelling, m))

    def count(spelling: str) -> str:
        n = len({o.record for o in seen[spelling]})
        return f"{n} record{'s' if n != 1 else ''}"

    def records(spelling: str) -> str:
        ids = sorted({o.record for o in seen[spelling]})
        return "      " + ", ".join(ids)

    hits = [p for p in people.persons
            if any(q in ascii_key(s) for s in (*p.spellings(), *p.not_))]
    for p in hits:
        lines.append(p.name)
        for label, names in (("fix", p.fix), ("accept", p.accept), ("not", p.not_)):
            if names:
                lines.append(f"  {label}: " + "; ".join(names))
        spellings = sorted(by_person.get(id(p), []), key=lambda sm: sm[0] != p.name)
        if not spellings:
            lines.append("  (in no record)")
        for spelling, m in spellings:
            note = {"exact": "", "accepted": "  accepted", "fix": "  -> will be corrected",
                    "cosmetic": "  -> will be corrected (accents/punctuation)",
                    "partial": "  ? may be this person"}.get(m.kind, "")
            lines.append(f"  {spelling:<40} {count(spelling):>11}{note}")
            if all_records or m.kind != "exact":
                lines.append(records(spelling))
        lines.append("")

    if orphans:
        lines.append("Not in people.yaml:")
        for spelling, m in sorted(orphans, key=lambda sm: sort_key(sm[0])):
            note = ("  ? may be " + " | ".join(p.name for p in m.candidates)
                    if m.candidates else "")
            lines.append(f"  {spelling:<40} {count(spelling):>11}{note}")
            lines.append(records(spelling))
    if not hits and not orphans:
        lines.append(f"no person or record name contains {query!r}")
    return lines


# ---------------------------------------------------------------------------------------------
# Writing the records and the file
# ---------------------------------------------------------------------------------------------


def rewrite(db: Database, changes: list[tuple[Occurrence, str]]) -> list[Path]:
    """Write people's new spellings (`canonical` "Last, Given") into the records and section
    files, each in its field's form; comments and layout kept. Every file is checked before it
    is written, and a file the YAML writer would reformat is refused. Returns the files
    changed."""
    from acad.enrich.enrich import _plain
    from acad.models.publication import Publication
    from acad.models.sections import SECTION_FILES
    from acad.models.talk import Talk

    by_file: dict[Path, list[tuple[Occurrence, str]]] = defaultdict(list)
    for occ, new in changes:
        if occ.file is None or not occ.loc:
            raise ValueError(f"no location for {occ.name!r} in {occ.record}")
        by_file[occ.file].append((occ, new))
    written = []
    for path, items in sorted(by_file.items()):
        text = path.read_text(encoding="utf-8")
        data = yamlio.load(path)
        flush = yamlio.dumps(data, flush=True) == text
        if not flush and yamlio.dumps(data) != text:
            raise ValueError(f"{path.name}: the YAML writer would change its layout; edit "
                             "the names by hand")
        for occ, new in items:
            node = data
            for key in occ.loc[:-1]:
                node = node[key]
            if node[occ.loc[-1]] != occ.name:
                raise ValueError(f"{path.name}: expected {occ.name!r} at {occ.field}")
            node[occ.loc[-1]] = occ.written(new)
        plain = _plain(data)
        if path.parent == db.paths.publications:
            Publication.model_validate(plain)
        elif path.parent == db.paths.talks:
            Talk.model_validate(plain)
        elif path.name in SECTION_FILES:
            model, shape = SECTION_FILES[path.name]
            for item in plain if shape == "list" else [plain]:
                model.model_validate(item)
        yamlio.dump(data, path, flush=flush)
        written.append(path)
    return written


def header(path: Path) -> str:
    """The comment block at the top of a YAML file (kept when the tool rewrites the file)."""
    if not path.exists():
        return ""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        if not line.startswith("#"):
            break
        lines.append(line)
    return "".join(lines)


def write_people(paths: Paths, persons: list[Person]) -> Path:
    """Replace data/people.yaml with these persons, sorted, keeping the file's header. Lists
    are written one name per line ("- Doe, Jane"), so no name needs quotes."""
    from ruamel.yaml.comments import CommentedSeq

    path = people_path(paths)
    entries = CommentedSeq(_entry(p) for p in sorted(persons, key=lambda p: sort_key(p.name)))
    text = yamlio.dumps(entries, flush=True) if entries else ""
    path.write_text(header(path) + text, encoding="utf-8")
    write_names_schema(paths)
    return path


def _entry(person: Person) -> Any:
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    entry = CommentedMap()
    for key, value in person.model_dump(by_alias=True, exclude_defaults=True).items():
        entry[key] = CommentedSeq(value) if isinstance(value, list) else value
    return entry


def edit_people(paths: Paths, change: Callable[[Any], None]) -> Path:
    """Change data/people.yaml in place (comments and hand edits kept): `change` gets the list
    of entries as round-trip YAML. The result is checked, written and sorted."""
    from ruamel.yaml.comments import CommentedSeq

    from acad.enrich.enrich import _plain

    path = people_path(paths)
    data = yamlio.load(path) if path.exists() else None
    head = None
    if data is None:  # no entries yet: the file's comments become its header
        head = header(path)
        data = CommentedSeq()
    change(data)
    for item in _plain(data):
        Person.model_validate(item)
    if head is not None:
        path.write_text(head + yamlio.dumps(data, flush=True), encoding="utf-8")
    else:
        yamlio.dump(data, path, flush=True)
    sort_file(paths)
    return path


def add_persons(paths: Paths, persons: list[Person]) -> Path:
    """Add people to data/people.yaml, then sort it."""
    return edit_people(paths, lambda data: data.extend(_entry(p) for p in persons))


def entry_of(data: Any, name: str) -> Any:
    """The raw entry whose `name` is this."""
    for entry in data:
        if entry.get("name") == name:
            return entry
    raise KeyError(f"{name!r} is not a name in people.yaml")


def add_alias(entry: Any, key: str, alias: str) -> None:
    """Add a spelling to an entry's `fix`, `accept` or `not` list (one per line)."""
    from ruamel.yaml.comments import CommentedSeq

    if key not in entry or entry[key] is None:
        entry[key] = CommentedSeq()
    if alias not in entry[key]:
        entry[key].append(alias)


def drop_alias(entry: Any, alias: str) -> None:
    for key in ("fix", "accept", "not"):
        if key in entry and alias in entry[key]:
            entry[key].remove(alias)
            if not entry[key]:
                del entry[key]


def people_path(paths: Paths) -> Path:
    return paths.data / PEOPLE_FILE


def sort_file(paths: Paths) -> bool:
    """Sort data/people.yaml by surname (comments travel with their entries) and refresh the
    editor's name list. True if the order changed."""
    path = people_path(paths)
    data = yamlio.load(path) if path.exists() else None
    changed = False
    if data:
        names = [str(e.get("name", "")) if hasattr(e, "get") else "" for e in data]
        order = sorted(range(len(data)), key=lambda i: sort_key(names[i]))
        if order != list(range(len(data))):
            items = [data[i] for i in order]
            comments = {order.index(i): c for i, c in data.ca.items.items() if i in order}
            list.__init__(data, items)  # same object: the file's header comment stays
            data.ca.items.clear()
            data.ca.items.update(comments)  # comments on the "- " lines move with their entry
            yamlio.dump(data, path, flush=True)
            changed = True
    write_names_schema(paths)
    return changed


def names_schema(names: list[str]) -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "description": "Every name in data/people.yaml, suggested while typing a person's "
                       "name. Generated by `acad people` and `acad schema`; do not edit.",
        "type": "string",
        "examples": sorted(set(names), key=sort_key),
    }


def write_names_schema(paths: Paths) -> Path:
    """schemas/people-names.schema.json from data/people.yaml (read leniently: a broken entry
    is skipped here and reported by `acad validate`)."""
    from acad.schemas import NAMES_SCHEMA, render

    path = people_path(paths)
    data = yamlio.load(path) if path.exists() else None
    names = [str(e["name"]) for e in data or [] if hasattr(e, "get") and e.get("name")]
    out = paths.root / "schemas" / NAMES_SCHEMA
    out.parent.mkdir(exist_ok=True)
    text = render(names_schema(names))
    if not out.exists() or out.read_text(encoding="utf-8") != text:
        out.write_text(text, encoding="utf-8")
    return out
