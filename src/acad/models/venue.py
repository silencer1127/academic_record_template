"""Journals and conference series you publish in, with their open-access policy (data/venues.yaml).

The policy is a default for new papers only: each paper's own `oa` (status and embargo) is the
true value (you may pay for gold in one paper and not another), and changing a venue never
changes an existing paper.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from acad.models.common import Model, OAStatus, PartialDate, private


class PolicyOption(Model):
    """One route for sharing a version, as Open Policy Finder lists it."""

    embargo_months: int | None = None  # 0 = no embargo
    fee: bool = False  # an OA fee (APC) is involved
    licenses: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)  # "Author's Homepage", "Any Website", ...
    conditions: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)  # funders, mandates
    notes: list[str] = Field(default_factory=list)


class Policy(Model):
    checked: PartialDate | None = None  # when it was last fetched or looked up
    submitted: list[PolicyOption] = Field(default_factory=list)
    accepted: list[PolicyOption] = Field(default_factory=list)
    published: list[PolicyOption] = Field(default_factory=list)


class VenueInfo(Model):
    name: str  # as written in the records (conferences: the series, without number and year)
    kind: Literal["journal", "conference"]
    names: list[str] = Field(default_factory=list)  # other spellings used in the records
    publisher: str | None = None
    issn: list[str] = Field(default_factory=list)
    policy_url: str | None = None  # https://openpolicyfinder.jisc.ac.uk/publication/<n>
    # subscription: no OA option; hybrid: OA for a fee per paper; gold: every paper OA (APC);
    # diamond: every paper OA, no fee
    model: Literal["subscription", "hybrid", "gold", "diamond"] | None = None
    oa_default: OAStatus | None = None  # what a new paper here gets unless you buy OA
    # months before the accepted manuscript may go on your homepage (green default), filled from
    # the policy; pre-fills a new paper's `oa.embargo`
    embargo_default: int | None = Field(default=None, ge=0)
    # wording the publisher requires on a self-archived accepted manuscript; replaces the
    # standard notice on the web copy. Placeholders: {journal} {year} {doi} {publisher}
    notice: str | None = None
    policy: Policy | None = None
    notes: str | None = private(default=None)
