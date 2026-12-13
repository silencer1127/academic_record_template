"""Presentations: one YAML file per talk in data/talks/."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from acad.models.common import Model, PartialDate, Scope
from acad.models.publication import Links

TalkKind = Literal[
    "invited_talk", "seminar", "selected_oral", "keynote", "plenary", "grand_rounds",
    "lecture", "workshop", "panel", "moderator", "visiting_professorship", "other",
]


class Location(Model):
    city: str | None = None
    region: str | None = None
    country: str | None = None


class Talk(Model):
    id: str
    date: PartialDate  # must be exact (YYYY-MM-DD); outputs format it as needed
    title: str
    kind: TalkKind
    event: str | None = None  # e.g. "IEEE 14th International Symposium on Biomedical Imaging"
    event_abbrev: str | None = None  # e.g. "ISBI"
    series: str | None = None  # e.g. "Laboratory speaker series"
    host: str | None = None  # lab / department, e.g. "Department of Neurology"
    institution: str | None = None  # e.g. "Massachusetts General Hospital & Harvard Medical School"
    location: Location = Field(default_factory=Location)
    scope: Scope
    invited: bool = True
    format: Literal["in_person", "virtual", "hybrid"] | None = None
    status: Literal["scheduled", "delivered", "cancelled", "postponed"] = "delivered"
    recognition: str | None = None  # e.g. "Finalist, best paper award"
    sponsor: str | None = None  # outside sponsor, per HMS rules (none so far)
    based_on: list[str] = Field(default_factory=list)  # IDs of the abstract/paper presented
    links: Links = Field(default_factory=Links)
    notes: str | None = Field(default=None, json_schema_extra={"private": True})

    @field_validator("date")
    @classmethod
    def _exact_date(cls, value: PartialDate) -> PartialDate:
        if not value.is_exact:
            raise ValueError(f"a talk needs an exact date (YYYY-MM-DD), got {value}")
        return value

    def sort_key(self) -> tuple:
        return (self.date.key, self.id)
