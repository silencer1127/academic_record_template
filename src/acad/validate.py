"""Checks that span records or need the whole database (schema checks happen while loading)."""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from acad.db import Database, Issue
from acad.facts import names_in, strings
from acad.files import is_known_file
from acad.ids import check_id, talk_id_date
from acad.models.publication import FOLLOWED_BY_TARGETS, PUBLIC_STATUSES, Publication


def validate(db: Database) -> list[Issue]:
    """Run every check; returns loading issues plus cross-record issues."""
    issues = list(db.issues)
    for check in (_profile, _ids, _authors, _followed_by, _talks, _identifiers, _titles,
                  _dates, _mentees, _names, _facts, _venues, _open_access, _files):
        issues.extend(check(db))
    return issues


def _err(db: Database, rid: str, msg: str, *loc: int | str) -> Issue:
    return Issue("error", db.sources.get(rid), msg, db.line(rid, *loc), rid)


def _warn(db: Database, rid: str, msg: str, *loc: int | str) -> Issue:
    return Issue("warning", db.sources.get(rid), msg, db.line(rid, *loc), rid)


def _a(word: str) -> str:
    return f"an {word}" if word[:1] in "aeiou" else f"a {word}"


def _profile(db: Database) -> list[Issue]:
    if db.profile is None:
        path = db.paths.data / "profile.yaml"
        return [Issue("error", path, "profile.yaml is missing or invalid; it is needed to "
                      "recognize your name in author lists")]
    return []


def _ids(db: Database) -> list[Issue]:
    out = []
    for pub in db.publications.values():
        if msg := check_id(pub.id, pub.type):
            out.append(_err(db, pub.id, msg, "id"))
    for talk in db.talks.values():
        if msg := check_id(talk.id, "talk"):
            out.append(_err(db, talk.id, msg, "id"))
    clash = set(db.publications) & set(db.talks)
    for rid in sorted(clash):
        out.append(_err(db, rid, f"id {rid!r} is used by both a publication and a talk"))
    return out


def _authors(db: Database) -> list[Issue]:
    if db.profile is None:
        return []
    out = []
    for pub in db.publications.values():
        mine = [a for a in pub.authors if db.is_me(a)]
        if not mine:
            out.append(_err(db, pub.id, "none of the authors matches your name variants in "
                            "profile.yaml", "authors"))
        elif len(mine) > 1:
            out.append(_err(db, pub.id, "your name matches more than one author", "authors"))
        for i, a in enumerate(pub.authors):
            if a.mentee and db.is_me(a):
                out.append(_err(db, pub.id, "you are marked as a mentee", "authors", i))
            elif a.mentee and db.mentee_for(a) is None:
                out.append(_err(db, pub.id, f"mentee {a.name!r} is no mentee's `person` in "
                                "mentees.yaml", "authors", i))
    return out


def _followed_by(db: Database) -> list[Issue]:
    out = []
    for pub in db.publications.values():
        allowed = FOLLOWED_BY_TARGETS.get(pub.type, set())
        for i, target_id in enumerate(pub.followed_by):
            if target_id == "external":
                continue
            loc = ("followed_by", i)
            if target_id == pub.id:
                out.append(_err(db, pub.id, "followed_by points to itself", *loc))
                continue
            target = db.publications.get(target_id)
            if target is None:
                out.append(_err(db, pub.id, f"followed_by: unknown id {target_id!r}", *loc))
            elif target.type not in allowed:
                out.append(_err(db, pub.id, f"followed_by: {target_id!r} is {_a(target.type)}; "
                                f"{_a(pub.type)} can only be followed by "
                                f"{' or '.join(sorted(allowed))}", *loc))
    return out


def _talks(db: Database) -> list[Issue]:
    out = []
    for talk in db.talks.values():
        id_date = talk_id_date(talk.id)
        if id_date and id_date != talk.date.key:
            out.append(_warn(db, talk.id, f"the date in the id {id_date} differs from date "
                             f"{talk.date} (ids never change, so this is only a warning)",
                             "date"))
        for i, ref in enumerate(talk.based_on):
            if ref not in db.publications:
                out.append(_err(db, talk.id, f"based_on: unknown publication id {ref!r}",
                                "based_on", i))
    return out


def _identifiers(db: Database) -> list[Issue]:
    out = []
    for field in ("doi", "pmid", "pmcid"):
        seen: dict[str, list[str]] = defaultdict(list)
        for pub in db.publications.values():
            value = getattr(pub.ids, field)
            if value:
                seen[value.strip().lower()].append(pub.id)
        for value, ids in seen.items():
            if len(ids) > 1:
                out.append(_err(db, ids[0], f"{field} {value} is shared by {', '.join(ids)}",
                                "ids", field))
    for pub in db.publications.values():
        doi = pub.ids.doi
        if doi and (doi.lower().startswith(("http", "doi:")) or " " in doi):
            out.append(_err(db, pub.id, f"doi should be the bare identifier (10.xxxx/...): {doi}",
                            "ids", "doi"))
    return out


def _titles(db: Database) -> list[Issue]:
    """Titles should be plain ASCII: flag typographic dashes, quotes, etc."""
    out = []
    records = [*db.publications.values(), *db.talks.values()]
    for rec in records:
        odd = sorted({c for c in rec.title if ord(c) > 127})
        if odd:
            shown = " ".join(f"{c!r} (U+{ord(c):04X})" for c in odd)
            out.append(_warn(db, rec.id, f"title has non-ASCII characters: {shown}", "title"))
    return out


def _dates(db: Database) -> list[Issue]:
    out = []
    for pub in db.publications.values():
        if pub.status in PUBLIC_STATUSES - {"accepted"} and not (pub.date.published
                                                                  or pub.date.online):
            out.append(_warn(db, pub.id, f"status is {pub.status} but there is no "
                             "date.published or date.online", "status"))
    return out


def _mentees(db: Database) -> list[Issue]:
    out = []
    path = db.paths.data / "mentees.yaml"
    ids = [m.id for m in db.mentees]
    for mid in sorted({i for i in ids if ids.count(i) > 1}):
        out.append(Issue("error", path, f"duplicate mentee id {mid!r}"))
    persons: dict[str, str] = {}
    for m in db.mentees:
        key = db.people.canonical(m.person)
        if key in persons:
            out.append(Issue("error", path, f"{m.person!r} is the person of both "
                             f"{persons[key]!r} and {m.id!r}"))
        persons[key] = m.id
    out += _mentorship_periods(db)
    known = set(ids)
    for grant in db.section("funding.yaml"):
        if grant.mentee and grant.mentee not in known:
            out.append(Issue("error", db.paths.data / "funding.yaml",
                             f"grant {grant.title!r}: mentee {grant.mentee!r} not in mentees.yaml"))
    return out


def _record_span(pub: Publication, today: dt.date) -> tuple[dt.date, dt.date] | None:
    """The days a record can date from; an undated manuscript counts as now."""
    d = pub.date
    when = d.online or d.published or d.accepted or d.submitted
    if when is not None:
        return when.first_day(), when.last_day()
    if pub.status not in PUBLIC_STATUSES:
        return today, today
    return None


def _mentorship_periods(db: Database, today: dt.date | None = None) -> list[Issue]:
    """A mentee co-author on a record from their mentorship should be flagged (or marked
    `mentee: false` on purpose); a flag on a record from before the mentorship is suspicious."""
    today = today or dt.date.today()
    out = []
    for pub in sorted(db.publications.values(), key=lambda p: p.id):
        span = _record_span(pub, today)
        for i, a in enumerate(pub.authors):
            if a.group or db.is_me(a):
                continue
            m = db.mentee_for(a)
            if m is None or span is None:  # a flag without a mentee is an error in _authors
                continue
            first, last = span
            during = any(p.start.first_day() <= last and
                         (p.end is None or p.end.last_day() >= first) for p in m.all_periods())
            before = last < m.first_start.first_day()
            if not a.mentee and during and "mentee" not in a.model_fields_set:
                out.append(_warn(db, pub.id, f"{a.name} looks like your mentee {m.id} and the "
                                 f"record is from the mentorship, but is not flagged "
                                 f"`mentee: true` (write `mentee: false` if that is on purpose)",
                                 "authors", i))
            elif a.mentee and before:
                out.append(_warn(db, pub.id, f"{a.name} is flagged `mentee: true` but the record "
                                 f"is from before the mentorship of {m.id} started "
                                 f"({m.first_start})", "authors", i))
    return out


def name_problem(db: Database, name: str, first_last: bool = False) -> str | None:
    """What is wrong with a person's name, judged against people.yaml (None if nothing).
    `first_last`: the field writes names "First Last" (education, training)."""
    from acad.people import first_last as fl

    people = db.people
    show = fl if first_last else (lambda n: n)
    key = people.flip(name) if first_last else name
    if not first_last and "," not in key:
        return f"{name!r}: write the name \"Last, Given\""
    m = people.match(key)
    if m.ok:
        return None
    if m.correction:
        return f"{name!r}: write {show(m.correction)!r} (its spelling in people.yaml)"
    if m.kind == "partial":
        return (f"{name!r} is not in people.yaml; may be "
                + " | ".join(repr(show(p.name)) for p in m.candidates)
                + " (`acad people check` resolves it)")
    return f"{name!r} is not in people.yaml (`acad people check` adds the person)"


def _people_file(db: Database) -> list[Issue]:
    """people.yaml itself: a spelling may belong to one person only (error); two entries that
    look like the same person need merging or a `not` (warning)."""
    from acad.people import compact, people_path, similar

    path = people_path(db.paths)
    persons = db.people.persons
    out = []

    def line(i: int) -> int | None:
        return db.line("people.yaml", i, "name")

    owner: dict[str, int] = {}
    for i, p in enumerate(persons):
        for spelling in dict.fromkeys(p.spellings()):
            first = owner.setdefault(spelling, i)
            if first == i:
                continue
            if spelling == p.name == persons[first].name:
                msg = f"{p.name!r} has two entries"
            else:
                msg = f"{spelling!r} is listed under both {persons[first].name!r} and {p.name!r}"
            out.append(Issue("error", path, msg, line(i), "people.yaml"))
        if p.name in p.fix or p.name in p.accept:
            out.append(Issue("error", path, f"{p.name!r} lists its own name under fix/accept",
                             line(i), "people.yaml"))

    def apart(a: int, b: int) -> bool:
        x, y = persons[a], persons[b]
        return (compact(y.name) in {compact(n) for n in x.not_}
                or compact(x.name) in {compact(n) for n in y.not_})

    for i, x in enumerate(persons):
        for j in range(i + 1, len(persons)):
            y = persons[j]
            if x.name == y.name or apart(i, j):
                continue
            if compact(x.name) == compact(y.name) or similar(x.name, y.name):
                out.append(Issue(
                    "warning", path,
                    f"{x.name!r} and {y.name!r} look like the same person: merge them "
                    f"(`acad people rename \"{y.name}\" \"{x.name}\"`), or add "
                    f"`not: [\"{y.name}\"]` to {x.name!r} if they are two people",
                    line(j), "people.yaml"))
    return out


def _names(db: Database) -> list[Issue]:
    """Every person's name should be one spelling from people.yaml (warnings only)."""
    from acad.people import compact, occurrences, people_path

    if not db.people.persons:
        return [Issue("warning", people_path(db.paths), "people.yaml has no entries yet; "
                      "`acad people seed` drafts it from the records")]
    out = _people_file(db)
    for o in occurrences(db):
        if msg := name_problem(db, o.name):
            out.append(Issue("warning", o.file, msg, o.line, o.record))

    def section(filename: str, label: str, key: str, first_last: bool = False) -> None:
        path = db.paths.data / filename
        for i, entry in enumerate(db.section(filename)):
            values = getattr(entry, key)
            for j, name in enumerate(values if isinstance(values, list) else [values]):
                loc = (i, key, j) if isinstance(values, list) else (i, key)
                if msg := name_problem(db, name, first_last):
                    out.append(Issue("warning", path, f"{label}: {msg}",
                                     db.line(filename, *loc), filename))

    section("mentees.yaml", "mentee person", "person")
    section("education.yaml", "advisor", "advisors", first_last=True)
    section("training.yaml", "mentor", "mentors", first_last=True)
    surnames = {compact(p.name.split(",")[0]) for p in db.people.persons}
    for i, grant in enumerate(db.section("funding.yaml")):
        for j, pi in enumerate(grant.pi):
            if compact(pi) not in surnames:
                out.append(Issue("warning", db.paths.data / "funding.yaml",
                                 f"PI {pi!r}: nobody in people.yaml has this surname "
                                 "(`acad people check` adds the person)",
                                 db.line("funding.yaml", i, "pi", j), "funding.yaml"))
    return out


def _facts(db: Database) -> list[Issue]:
    """Every {{name}} placeholder in a section file must name a fact in facts.yaml."""
    out = []
    known = set(db.facts)
    for name in sorted(set(db.hand_facts) & set(db.computed_facts)):
        out.append(Issue("error", db.paths.data / "facts.yaml",
                         f"{name} is computed from the record (acad.stats.facts); rename or "
                         "remove it here"))
    for filename, content in db.sections.items():
        entries = content if isinstance(content, list) else [content]
        used = {n for e in entries for t in strings(e.model_dump(mode="json")) for n in names_in(t)}
        for name in sorted(used - known):
            out.append(Issue("error", db.paths.data / filename,
                             f"{{{{{name}}}}} is not defined in facts.yaml"))
    # Hand-written CV text (narrative, extras) uses #facts.<name>.
    for path in sorted((db.paths.root / "cv").glob("*/**/*.typ")):
        if path.name == "main.typ":
            continue
        text = path.read_text(encoding="utf-8")
        for name in sorted(set(re.findall(r"#facts\.([a-z][a-z0-9_]*)", text)) - known):
            line = next(i for i, t in enumerate(text.splitlines(), 1) if f"#facts.{name}" in t)
            out.append(Issue("error", path, f"#facts.{name} is not defined in facts.yaml", line))
    return out


def _venues(db: Database) -> list[Issue]:
    """Every journal/conference in the records should be in venues.yaml (once it exists)."""
    from acad.venues import VENUES_FILE, key, missing, venues

    if VENUES_FILE not in db.sections:
        return []
    out = []
    path = db.paths.data / VENUES_FILE
    seen: dict[str, str] = {}
    for v in venues(db):
        for name in (v.name, *v.names):
            other = seen.setdefault(key(name), v.name)
            if other != v.name:
                out.append(Issue("error", path, f"{name!r} matches both {other!r} and "
                                 f"{v.name!r}"))
    for pubs in missing(db).values():
        for pub in pubs:
            if pub.status in PUBLIC_STATUSES:
                out.append(_warn(db, pub.id, "venue is not in venues.yaml (run `acad venues "
                                 "sync`)", "journal" if pub.type == "journal_article"
                                 else "proceedings"))
    return out


def _open_access(db: Database) -> list[Issue]:
    """A green or bronze paper needs its embargo: without it the website never offers it."""
    from acad.models.common import EMBARGOED

    return [_warn(db, p.id, f"oa.status {p.oa.status} without `embargo` (months, 0 if none): "
                  "the website will not offer it", "oa")
            for p in db.publications.values()
            if p.oa and p.oa.status in EMBARGOED and p.oa.embargo is None]


def _files(db: Database) -> list[Issue]:
    root = db.paths.files
    if not root.is_dir():
        return []
    out = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        record = db.record(folder.name)
        if record is None:
            out.append(Issue("warning", folder, "folder has no matching record id"))
            continue
        if getattr(record, "type", None) == "abstract" and (folder / "author.pdf").is_file():
            out.append(Issue("warning", folder / "author.pdf", "abstracts use abstract.pdf (as "
                             "submitted) and publisher.pdf (as printed by the meeting or a "
                             "journal supplement); rename author.pdf"))
        for item in sorted(folder.iterdir()):
            if item.is_dir():
                if item.name != "fulltext_assets":
                    out.append(Issue("warning", item, "unexpected subfolder"))
            elif not is_known_file(item.name):
                out.append(Issue("warning", item, "unexpected file name (expected publisher.pdf, "
                                 "author.pdf, pmc.pdf, abstract.pdf, poster.pdf, slides.pdf, "
                                 "supp.pdf, supp-2.pdf, ...)"))
    for stray in sorted(p for p in root.iterdir() if p.is_file() and p.name != ".DS_Store"):
        out.append(Issue("warning", stray, "files/ should only contain one folder per record"))
    return out
