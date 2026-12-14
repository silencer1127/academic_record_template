"""`acad add doi <DOI>`: a new record from Crossref and NCBI.

Only creates: it refuses a DOI or ID that is already in the database and never edits an
existing paper. What it does on --write, besides writing data/publications/<ID>.yaml:
  - flags authors found in mentees.yaml (`mentee: true`) and says so;
  - takes `oa.status` from the venue's `oa_default` (and the CC licence for a gold default,
    the venue's `embargo_default` for a green one). From then on the paper's `oa` is yours:
    later changes to venues.yaml never touch it;
  - adds a new journal or conference series to venues.yaml (as `acad venues sync` would).
Things it cannot know (co-first/co-senior authors, which preprint this paper follows, genre)
are listed as notes for you to edit by hand.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from unidecode import unidecode

from acad import yamlio
from acad.db import Database, Issue
from acad.enrich.enrich import FIELD_ORDER, _norm, _plain, propose, yaml_value
from acad.enrich.http import Http
from acad.enrich.sources import Found, crossref, pubmed_ids
from acad.ids import check_id
from acad.models.common import EMBARGOED, Author
from acad.models.publication import FOLLOWED_BY_TARGETS, Publication
from acad.titles import known_terms, plain_punctuation, sentence_case
from acad.venues import append, find, new_entries

TYPES = {"journal-article": ("journal_article", "published"),
         "proceedings-article": ("conference_paper", "published"),
         "posted-content": ("preprint", "posted")}
STOPWORDS = set("""a an the of in on for and or to with without by from at as into via using
    is are was were be been its their our we this that these those between among across after
    before during under over toward towards versus vs new novel""".split())
FLOW = {"journal", "server", "proceedings", "date", "ids", "oa"}


class AddError(Exception):
    pass


@dataclass
class Draft:
    record: dict[str, Any]
    suggested_id: str
    venue_entry: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def type(self) -> str:
        return self.record["type"]


def _camel(word: str) -> str:
    parts = re.split(r"[^A-Za-z0-9]+", unidecode(word))
    return "".join(p if p[1:] != p[1:].lower() else p[:1].upper() + p[1:].lower()
                   for p in parts if p)


def suggest_id(found: Found, kind: str, title: str) -> str:
    """FirstAuthor_TwoKeywords (+ _Server for preprints). Only a starting point: pick the
    topic words yourself, the ID never changes once written."""
    family = found.authors[0][0] if found.authors else "Anon"
    surname = "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z]+", unidecode(family))
                      if p) or "Anon"
    words = [w for w in re.findall(r"[\w'-]+", title) if w.lower() not in STOPWORDS
             and not w.isdigit()]
    topic = "".join(_camel(w) for w in words[:2]) or "Topic"
    rid = f"{surname}_{topic}"
    if kind == "preprint":
        rid += "_" + re.sub(r"[^A-Za-z]", "", found.server or "Preprint")
    return rid


def _authors(db: Database, found: Found, notes: list[str]) -> list[dict[str, Any]]:
    """Crossref's authors, each checked against people.yaml: a spelling the file corrects
    (`fix`, or only accents/punctuation differ) is written the file's way; a likely match or
    an unknown person is listed in the notes for `acad people check`. Mentees are flagged."""
    out = []
    people = db.people
    for family, given in found.authors:
        family, given = plain_punctuation(family), plain_punctuation(given)
        if not given:
            out.append({"name": family, "group": True})
            continue
        a = {"name": f"{family}, {given}"}
        m = people.match(a["name"])
        if m.correction and m.correction != a["name"]:
            notes.append(f"wrote {m.correction} for Crossref's {a['name']} (people.yaml)")
            a["name"] = m.correction
        elif m.kind == "partial" and not db.is_me(Author(name=a["name"])):
            notes.append(f"{a['name']} is not in people.yaml; may be "
                         + " | ".join(p.name for p in m.candidates)
                         + ": `acad people check` resolves it")
        elif m.kind == "none" and people.persons and not db.is_me(Author(name=a["name"])):
            notes.append(f"{a['name']} is new: `acad people check` adds the person")
        mentee = db.mentee_for(Author(name=a["name"]))
        if mentee is not None:
            a["mentee"] = True
            notes.append(f"flagged {a['name']} as a mentee ({mentee.id})")
        out.append(a)
    if not any(db.is_me(Author(**a)) for a in out):
        notes.append("you are not in the author list as Crossref spells it: add that spelling "
                     "to `name_variants` in profile.yaml")
    return out


def _abbrev(db: Database, name: str, short: str | None) -> str | None:
    """The abbreviation our records already use for this journal, else Crossref's short title
    when it is really shorter."""
    used = Counter(p.journal.abbrev for p in db.publications.values()
                   if p.journal and p.journal.abbrev and _norm(p.journal.name) == _norm(name))
    if used:
        return used.most_common(1)[0][0]
    return short if short and _norm(short) != _norm(name) else None


def _proceedings(name: str) -> str:
    """'2026 IEEE 23rd International Symposium on Biomedical Imaging (ISBI)' -> without the
    leading year and the acronym in parentheses."""
    name = re.sub(r"^(?:19|20)\d{2}\s+", "", name)
    return re.sub(r"\s*\([A-Z][A-Za-z0-9'\- ]*\)$", "", name).strip()


def _set(rec: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    node = rec
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value


def draft(db: Database, http: Http, doi: str) -> Draft:
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi.strip(), flags=re.I)
    for pub in db.publications.values():
        if (pub.ids.doi or "").lower() == doi.lower():
            raise AddError(f"{doi} is already in the database as {pub.id}")
    found = crossref(http, doi)
    if found is None:
        raise AddError(f"Crossref does not know {doi} (arXiv and Zenodo DOIs are registered "
                       "with DataCite): add the record by hand")
    if found.type not in TYPES:
        raise AddError(f"Crossref type {found.type!r} is not handled here: add the record by "
                       "hand")
    kind, status = TYPES[found.type]
    notes: list[str] = []
    terms = known_terms(p.title for p in db.publications.values())
    title = plain_punctuation(sentence_case(found.title or "", terms))
    rec: dict[str, Any] = {"id": "", "type": kind, "status": status, "title": title,
                           "authors": _authors(db, found, notes)}
    if kind == "journal_article":
        rec["journal"] = {"name": found.container or "?"}
    elif kind == "preprint":
        rec["server"] = {"name": found.server or "?"}
    else:
        rec["proceedings"] = {"name": _proceedings(found.container or found.event_name or "?")}
        event: dict[str, Any] = {"name": _proceedings(found.event_name or found.container or "?")}
        if found.event_acronym:
            event["abbrev"] = found.event_acronym
        elif m := re.search(r"\(([A-Z][A-Za-z0-9]+)\)$", found.event_name or ""):
            event["abbrev"] = m.group(1)
        if found.event_location:
            place = [p.strip() for p in found.event_location.split(",")]
            event["city"], event["country"] = place[0], place[-1]
            notes.append(f"event place from Crossref ({found.event_location}): check city, "
                         "region and country")
        rec["event"] = event
    rec["ids"] = {"doi": doi}

    # the remaining fields exactly as `acad enrich` would fill them
    pub = Publication.model_validate(rec | {"id": "New_Record"})
    pmids = pubmed_ids(http, [doi.lower()])
    for c in propose(pub, found, pmids, terms=terms):
        if c.kind == "fill":
            _set(rec, c.path, c.new)
    if kind == "journal_article":
        rec["journal"].pop("abbrev", None)
        if abbrev := _abbrev(db, rec["journal"]["name"], found.container_short):
            rec["journal"]["abbrev"] = abbrev
    if found.abstract:
        rec["abstract"] = found.abstract
    else:
        notes.append("Crossref has no abstract: paste it from the journal page if you want it")

    pub = Publication.model_validate(rec | {"id": "New_Record"})
    venue_entry = None
    if kind != "preprint":
        venue = find(db, pub)
        if venue is None:
            db.publications["New_Record"] = pub
            try:
                entries = new_entries(db, {"New_Record": found.issn})
            finally:
                del db.publications["New_Record"]
            venue_entry = entries[0] if entries else None
            notes.append(f"new venue {venue_entry['name'] if venue_entry else '?'}: it is added "
                         "to venues.yaml; add its `policy_url`, run `acad venues fetch`, and set "
                         "this paper's `oa` by hand")
        elif venue.oa_default:
            rec["oa"] = {"status": venue.oa_default}
            if venue.oa_default in EMBARGOED:
                if venue.embargo_default is not None:
                    rec["oa"]["embargo"] = venue.embargo_default
                else:
                    notes.append(f"{venue.name} has no `embargo_default`: add `embargo` (months) "
                                 "to this paper's `oa` by hand")
            if venue.oa_default == "gold" and found.license:
                rec["oa"]["license"] = found.license
            notes.append(f"oa from {venue.name}'s default: change it if you bought open access "
                         "or the publisher makes it free to read (bronze)")
        else:
            notes.append(f"{venue.name} has no `oa_default`: set this paper's `oa` by hand")

    notes += _follow_ups(db, kind, title)
    notes.append("Crossref does not record co-first or co-senior authors: add `equal: first` "
                 "or `equal: senior` by hand")
    return Draft(rec, suggest_id(found, kind, title), venue_entry, notes)


def _follow_ups(db: Database, kind: str, title: str) -> list[str]:
    """Earlier preprints/abstracts this paper probably follows, or the paper a new preprint
    became. Only reported: existing records are never edited here."""
    out = []
    for p in db.publications.values():
        similar = difflib.SequenceMatcher(None, _norm(p.title), _norm(title)).ratio() >= 0.8
        if not similar:
            continue
        if kind in FOLLOWED_BY_TARGETS.get(p.type, set()) and not p.followed_by:
            out.append(f"{p.id} ({p.type}) looks like an earlier version: add "
                       f"`followed_by: [<new ID>]` to it")
        elif p.type in FOLLOWED_BY_TARGETS.get(kind, set()):
            out.append(f"this looks like an earlier version of {p.id}: add "
                       f"`followed_by: [{p.id}]` to the new record")
    return out


def to_node(rec: dict[str, Any]) -> CommentedMap:
    """Our YAML layout: each author as a block ("- name: Last, Given" then its flags, so no name
    needs quotes); one flow line for journal/date/ids/oa; event as a block."""
    node = CommentedMap()
    for key in sorted(rec, key=FIELD_ORDER.index):
        value = rec[key]
        if key == "authors":
            seq = CommentedSeq()
            for a in value:
                seq.append(CommentedMap(a))
            node[key] = seq
        elif isinstance(value, dict):
            m = CommentedMap((k, yaml_value(k, v)) for k, v in value.items())
            if key in FLOW:
                m.fa.set_flow_style()
            node[key] = m
        else:
            node[key] = yaml_value(key, value)
    return node


def write(db: Database, d: Draft, rid: str) -> tuple[str, list[Issue]]:
    """Write the record as `rid` (and its new venue); returns the path and its issues."""
    if problem := check_id(rid, d.type):
        raise AddError(problem)
    if rid in db.publications or rid in db.talks:
        raise AddError(f"ID {rid} is already used")
    path = db.paths.publications / f"{rid}.yaml"
    if path.exists():
        raise AddError(f"{path.name} already exists")
    node = to_node(d.record | {"id": rid})
    Publication.model_validate(_plain(node))  # never write a record that would not load
    yamlio.dump(node, path)
    if d.venue_entry:
        append(db, [d.venue_entry])
    from acad.validate import validate

    fresh = Database.load(db.paths)
    issues = [i for i in validate(fresh) if i.record == rid or
              (i.file is not None and i.file.name == path.name)]
    return str(path.relative_to(db.paths.root)), issues

