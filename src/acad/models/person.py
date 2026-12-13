"""People's names (data/people.yaml): one entry per person, with the one spelling every record
uses. The tool keeps the file sorted by surname (`acad people sort`)."""

from __future__ import annotations

from pydantic import Field, field_validator

from acad.models.common import Model, PersonName, private

__all__ = ["Person", "PersonName", "check_last_given"]


def check_last_given(name: str) -> str:
    """'Last, Given' with exactly one comma and both parts present."""
    if name.count(",") != 1:
        raise ValueError(f'a name must be "Last, Given" with exactly one comma: {name!r}')
    last, given = (part.strip() for part in name.split(","))
    if not last or not given:
        raise ValueError(f"a name needs both last and given names: {name!r}")
    return name


class Person(Model):
    """One person. `name` is the spelling every record should use ("Doe, Jane A.")."""

    name: str
    # wrong or incomplete spellings seen in records; the tool corrects them to `name`
    fix: list[str] = Field(default_factory=list)
    # other legitimate names of the same person (e.g. before marriage); left as written
    accept: list[str] = Field(default_factory=list)
    # similar names that belong to someone else; the tool stops asking about them
    not_: list[str] = Field(default_factory=list, alias="not")
    notes: str | None = private(default=None)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return check_last_given(value)

    @field_validator("fix", "accept", "not_")
    @classmethod
    def _names(cls, values: list[str]) -> list[str]:
        for v in values:
            if "," not in v:
                raise ValueError(
                    f"{v!r} is not a \"Last, Given\" name; inside [ ] put each name in quotes: "
                    f'["Doe, Jane", "Doe, J."], or write one name per line with "- "')
            check_last_given(v)
        return values

    def spellings(self) -> list[str]:
        """The canonical name plus every alias that means this person."""
        return [self.name, *self.fix, *self.accept]
