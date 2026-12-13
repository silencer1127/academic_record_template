"""Building blocks shared by every record type: dates, periods, roles, authors."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from functools import total_ordering
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    WithJsonSchema,
    model_validator,
)
from pydantic_core import core_schema

# ---------------------------------------------------------------------------
# Base model
# ---------------------------------------------------------------------------


class Model(BaseModel):
    """Strict base: unknown keys are errors (catches typos), numbers are accepted for strings."""

    model_config = ConfigDict(extra="forbid", coerce_numbers_to_str=True, frozen=False)


def private(**kwargs: Any) -> Any:
    """A field that must never reach public output (website). Recorded in the JSON schema."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra["private"] = True
    return Field(json_schema_extra=extra, **kwargs)


Scope = Literal["local", "regional", "national", "international"]

# ---------------------------------------------------------------------------
# Partial dates: "2021", "2021-02", "2021-02-15"
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?$")


# Open-access tier of a paper: gold = the publisher's version is open under an
# open licence (fully OA journal, or OA bought in a hybrid one); bronze = free to read at the
# publisher without an open licence, after `embargo` months; green = the accepted manuscript may
# go on your homepage after `embargo` months; closed = neither.
OAStatus = Literal["gold", "bronze", "green", "closed"]
EMBARGOED = ("green", "bronze")  # the tiers that carry an embargo


@total_ordering
@dataclass(frozen=True)
class PartialDate:
    """A date known to year, month, or day precision. Orders by (year, month, day), unknown = 0."""

    year: int
    month: int | None = None
    day: int | None = None

    def __post_init__(self) -> None:
        if self.day is not None and self.month is None:
            raise ValueError("a day requires a month")
        if self.month is not None and not 1 <= self.month <= 12:
            raise ValueError(f"month out of range: {self.month}")
        if self.day is not None:
            dt.date(self.year, self.month, self.day)  # raises on impossible dates

    # -- parsing ------------------------------------------------------------
    @classmethod
    def parse(cls, value: Any) -> PartialDate:
        if isinstance(value, PartialDate):
            return value
        if isinstance(value, dt.datetime):
            value = value.date()
        if isinstance(value, dt.date):
            return cls(value.year, value.month, value.day)
        if isinstance(value, int) and not isinstance(value, bool):
            return cls(value)
        if isinstance(value, str):
            m = _DATE_RE.match(value.strip())
            if m:
                y, mo, d = m.groups()
                return cls(int(y), int(mo) if mo else None, int(d) if d else None)
        raise ValueError(f"not a date (expected YYYY, YYYY-MM or YYYY-MM-DD): {value!r}")

    # -- properties ---------------------------------------------------------
    @property
    def is_exact(self) -> bool:
        return self.day is not None

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.year, self.month or 0, self.day or 0)

    def __lt__(self, other: PartialDate) -> bool:
        return self.key < other.key

    def first_day(self) -> dt.date:
        """The earliest day this date can mean: 2021-12 -> 2021-12-01, 2021 -> 2021-01-01."""
        return dt.date(self.year, self.month or 1, self.day or 1)

    def last_day(self) -> dt.date:
        """The latest day this date can mean: 2021-12 -> 2021-12-31, 2021 -> 2021-12-31."""
        if self.day is not None:
            return dt.date(self.year, self.month, self.day)
        if self.month is None:
            return dt.date(self.year, 12, 31)
        nxt = dt.date(self.year + self.month // 12, self.month % 12 + 1, 1)
        return nxt - dt.timedelta(days=1)

    # -- formatting -----------------------------------------------------------
    def iso(self) -> str:
        if self.month is None:
            return f"{self.year:04d}"
        if self.day is None:
            return f"{self.year:04d}-{self.month:02d}"
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"

    def __str__(self) -> str:
        return self.iso()

    # -- pydantic integration ---------------------------------------------------
    @classmethod
    def __get_pydantic_core_schema__(
        cls, _source: Any, _handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        return core_schema.no_info_plain_validator_function(
            cls.parse,
            serialization=core_schema.plain_serializer_function_ser_schema(
                lambda d: d.iso(), when_used="always"
            ),
            json_schema_input_schema=core_schema.union_schema(
                [core_schema.str_schema(pattern=_DATE_RE.pattern), core_schema.int_schema()]
            ),
        )


# ---------------------------------------------------------------------------
# Periods and roles
# ---------------------------------------------------------------------------


class Period(Model):
    """A span of time. `end` omitted = ongoing."""

    start: PartialDate
    end: PartialDate | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Period:
        if self.end is not None and self.end < self.start:
            raise ValueError(f"end {self.end} is before start {self.start}")
        return self

    def is_current(self, today: dt.date | None = None) -> bool:
        today = today or dt.date.today()
        return self.end is None or self.end.key >= (today.year, today.month, today.day)


class Dated(Model):
    """Mixin for entries that happen over time: either start/end, or a list of periods
    (for non-consecutive spans such as two separate internships at the same place)."""

    start: PartialDate | None = None
    end: PartialDate | None = None
    periods: list[Period] | None = None

    @model_validator(mode="after")
    def _one_form(self) -> Dated:
        if self.periods is not None:
            if self.start is not None or self.end is not None:
                raise ValueError("use either start/end or periods, not both")
            if not self.periods:
                raise ValueError("periods must not be empty")
        elif self.start is None:
            raise ValueError("start is required (or give periods)")
        elif self.end is not None and self.end < self.start:
            raise ValueError(f"end {self.end} is before start {self.start}")
        return self

    def all_periods(self) -> list[Period]:
        if self.periods is not None:
            return list(self.periods)
        assert self.start is not None
        return [Period(start=self.start, end=self.end)]

    @property
    def first_start(self) -> PartialDate:
        return min(p.start for p in self.all_periods())

    def is_current(self, today: dt.date | None = None) -> bool:
        return any(p.is_current(today) for p in self.all_periods())


class Role(Model):
    """A titled role inside an organization or committee, e.g. 'Chair, Program Committee'."""

    title: str
    start: PartialDate | None = None
    end: PartialDate | None = None


# ---------------------------------------------------------------------------
# Authors
# ---------------------------------------------------------------------------

# A field holding a person's "Last, Given" name. In the JSON schemas it becomes a reference to
# schemas/people-names.schema.json, which lists every name in data/people.yaml, so the editor
# suggests the right spelling (accents included) as you type. Any text is still accepted.
PersonName = Annotated[str, WithJsonSchema({"type": "string", "x-person-name": True})]


class Author(Model):
    """One author in a byline. `name` is "Last, Given Middle" (e.g. "Doe, Jane A.").
    Collective authors (consortia) set `group: true` and give the name as written."""

    name: PersonName
    # true: your mentee on this work (counted in the CV's mentee section). Write `false` to say
    # on purpose that it isn't (silences the validator's mentorship-period warning).
    mentee: bool = False
    equal: Literal["first", "senior"] | None = None
    group: bool = False

    @model_validator(mode="after")
    def _name_form(self) -> Author:
        if not self.group:
            if self.name.count(",") != 1:
                raise ValueError(
                    f'author name must be "Last, Given" with exactly one comma: {self.name!r}'
                )
            last, given = (part.strip() for part in self.name.split(","))
            if not last or not given:
                raise ValueError(f"author name needs both last and given names: {self.name!r}")
        return self

    @property
    def last(self) -> str:
        return self.name if self.group else self.name.split(",")[0].strip()

    @property
    def given(self) -> str:
        return "" if self.group else self.name.split(",")[1].strip()


def first_last(name: str) -> str:
    """'Doe, Jane A.' -> 'Jane A. Doe' (how the CV shows people outside author lists)."""
    last, sep, given = name.partition(",")
    return f"{given.strip()} {last.strip()}" if sep else name


def normalize_name(name: str) -> str:
    """Comparison form of a "Last, Given" name: case-folded, single spaces, no periods."""
    return re.sub(r"\s+", " ", name.replace(".", " ")).strip().casefold()


def person_key(name: str) -> tuple[str, str] | None:
    """(surname, first given name) of a "Last, Given" name, ignoring middle names and initials:
    'Novak, Mark D.' and 'Novak, Mark' give the same key. None for a group name."""
    n = normalize_name(name)
    if "," not in n:
        return None
    surname, given = (x.strip() for x in n.split(",", 1))
    first = given.split()
    return (surname, first[0]) if first else None
