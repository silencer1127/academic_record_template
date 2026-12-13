"""Loading the whole database from data/ into validated objects, collecting problems as Issues."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAMLError

from acad import yamlio
from acad.models.common import Author, normalize_name
from acad.models.publication import FOLLOW_UP_STATUSES, Publication
from acad.models.sections import SECTION_FILES, Editorial, Fact, Mentee, Profile
from acad.models.talk import Talk
from acad.paths import Paths

if TYPE_CHECKING:
    from acad.people import People


@dataclass
class Issue:
    level: Literal["error", "warning"]
    file: Path | None
    message: str
    line: int | None = None
    record: str | None = None

    def where(self, root: Path) -> str:
        if self.file is None:
            return "(database)"
        try:
            name = str(self.file.relative_to(root))
        except ValueError:
            name = str(self.file)
        return f"{name}:{self.line}" if self.line else name


@dataclass
class Database:
    paths: Paths
    profile: Profile | None = None
    publications: dict[str, Publication] = field(default_factory=dict)
    talks: dict[str, Talk] = field(default_factory=dict)
    sections: dict[str, Any] = field(default_factory=dict)  # file name -> list[...] | model
    sources: dict[str, Path] = field(default_factory=dict)  # record id -> YAML file
    raw: dict[str, Any] = field(default_factory=dict)  # record id -> round-trip YAML (line numbers)
    issues: list[Issue] = field(default_factory=list)
    _computed: dict[str, Fact] | None = field(default=None, repr=False)
    _people: Any = field(default=None, repr=False)

    # -- convenience accessors -------------------------------------------------------------
    def section(self, filename: str) -> Any:
        model, shape = SECTION_FILES[filename]
        default = [] if shape == "list" else model()
        return self.sections.get(filename, default)

    @property
    def mentees(self) -> list[Mentee]:
        return self.section("mentees.yaml")

    @property
    def editorial(self) -> Editorial:
        return self.section("editorial.yaml")

    @property
    def hand_facts(self) -> dict[str, Fact]:
        """The numbers you keep in facts.yaml."""
        return self.section("facts.yaml").root

    @property
    def computed_facts(self) -> dict[str, Fact]:
        """Numbers computed from the record (acad.stats.facts), cached."""
        if self._computed is None:
            from acad.stats.facts import computed_facts

            self._computed = computed_facts(self)
        return self._computed

    @property
    def facts(self) -> dict[str, Fact]:
        """Every number CV text can quote: computed ones plus facts.yaml."""
        return {**self.computed_facts, **self.hand_facts}

    @property
    def people(self) -> People:
        """data/people.yaml, indexed for matching names (acad.people), cached."""
        if self._people is None:
            from acad.people import People

            self._people = People.from_db(self)
        return self._people

    def is_me(self, author: Author) -> bool:
        if self.profile is None or author.group:
            return False
        mine = {normalize_name(v) for v in self.profile.name_variants}
        return normalize_name(author.name) in mine

    def mentee_for(self, author: Author) -> Mentee | None:
        """The mentee this author is: the author's name, resolved through people.yaml (so a
        spelling the file corrects still counts), equals the mentee's `person`. Your own name
        (`is_me`) stays exact."""
        if author.group:
            return None
        name = self.people.canonical(author.name)
        for m in self.mentees:
            if self.people.canonical(m.person) == name:
                return m
        return None

    def is_followed(self, pub: Publication) -> bool:
        """True if a full publication followed this work: a target that is
        accepted, in press, or published, or 'external'. Links to unpublished manuscripts
        don't count yet."""
        for target_id in pub.followed_by:
            if target_id == "external":
                return True
            target = self.publications.get(target_id)
            if target is not None and target.status in FOLLOW_UP_STATUSES:
                return True
        return False

    def record(self, record_id: str) -> Publication | Talk | None:
        return self.publications.get(record_id) or self.talks.get(record_id)

    # -- loading -----------------------------------------------------------------------------
    @classmethod
    def load(cls, paths: Paths | None = None) -> Database:
        db = cls(paths=paths or Paths())
        db._load_records(db.paths.publications, Publication, db.publications)
        db._load_records(db.paths.talks, Talk, db.talks)
        db._load_sections()
        return db

    def _error(self, file: Path | None, message: str, line: int | None = None,
               record: str | None = None) -> None:
        self.issues.append(Issue("error", file, message, line, record))

    def _warn(self, file: Path | None, message: str, line: int | None = None,
              record: str | None = None) -> None:
        self.issues.append(Issue("warning", file, message, line, record))

    def _read(self, path: Path) -> Any:
        try:
            return yamlio.load(path)
        except YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            self._error(path, f"YAML syntax error: {getattr(exc, 'problem', exc)}",
                        mark.line + 1 if mark else None)
            return None

    def _load_records(self, folder: Path, model: type[BaseModel], target: dict) -> None:
        if not folder.is_dir():
            return
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or path.is_dir():
                continue
            if path.suffix == ".yml":
                self._error(path, "use the .yaml extension")
                continue
            if path.suffix != ".yaml":
                self._warn(path, "unexpected file in a records folder (only .yaml belongs here)")
                continue
            data = self._read(path)
            if data is None:
                continue
            if not isinstance(data, dict):
                self._error(path, "a record file must contain a single mapping", 1)
                continue
            record_id = data.get("id")
            if record_id != path.stem:
                self._error(path, f"id {record_id!r} must equal the file name {path.stem!r}",
                            yamlio.line_of(data, ["id"]), path.stem)
            obj = self._validate_record(model, data, path, path.stem)
            if obj is None:
                continue
            if obj.id in target:
                self._error(path, f"duplicate id {obj.id!r} (also in {self.sources[obj.id].name})")
                continue
            target[obj.id] = obj
            self.sources[obj.id] = path
            self.raw[obj.id] = data

    def line(self, record_id: str, *loc: int | str) -> int | None:
        """Line number of a field inside a record's YAML file, for error messages."""
        data = self.raw.get(record_id)
        return yamlio.line_of(data, loc) if data is not None else None

    def _validate_record(self, model: type[BaseModel], data: Any, path: Path,
                         record: str) -> Any:
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            for err in exc.errors():
                loc = tuple(err["loc"])
                msg = err["msg"].removeprefix("Value error, ")
                where = ".".join(str(p) for p in loc)
                self._error(path, f"{where}: {msg}" if where else msg,
                            yamlio.line_of(data, loc), record)
            return None

    def _load_sections(self) -> None:
        for filename, (model, shape) in SECTION_FILES.items():
            path = self.paths.data / filename
            if not path.exists():
                continue
            data = self._read(path)
            if data is None:
                # an empty file is fine: treat as no entries
                continue
            self.raw[filename] = data  # line numbers for section issues
            if shape == "map":
                if not isinstance(data, dict):
                    self._error(path, "this file must contain a mapping", 1)
                    continue
                obj = self._validate_record(model, data, path, filename)
                if obj is not None:
                    self.sections[filename] = obj
                    if isinstance(obj, Profile):
                        self.profile = obj
            else:
                if not isinstance(data, list):
                    self._error(path, "this file must contain a list of entries", 1)
                    continue
                entries = []
                for i, item in enumerate(data):
                    try:
                        entries.append(model.model_validate(item))
                    except ValidationError as exc:
                        for err in exc.errors():
                            loc = (i, *err["loc"])
                            msg = err["msg"].removeprefix("Value error, ")
                            where = ".".join(str(p) for p in err["loc"])
                            self._error(path, f"entry {i + 1}: {where}: {msg}" if where
                                        else f"entry {i + 1}: {msg}",
                                        yamlio.line_of(data, loc), filename)
                self.sections[filename] = entries
        # stray YAML files in data/ that aren't a known section
        known = set(SECTION_FILES)
        for path in sorted(self.paths.data.glob("*.y*ml")):
            if path.name not in known:
                self._warn(path, "not a known section file (see acad/models/sections.py)")
