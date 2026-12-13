"""Profile and CV sections. Each is one YAML file in data/.

Field names follow what the HMS CV guideline asks for in each section, so the Harvard
template can render them without extra hand-typed text.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, RootModel, StringConstraints, model_validator

from acad.models.common import (
    Dated,
    Model,
    PartialDate,
    PersonName,
    Role,
    Scope,
    first_last,
    private,
)
from acad.models.person import Person
from acad.models.venue import VenueInfo

# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------


class Profile(Model):
    name: str  # "Jane Doe"
    display_name: str | None = None  # "Jane A. Doe, Ph.D."
    alternative_names: list[str] = Field(default_factory=list)
    # How my name appears in author lists ("Last, Given"); used to detect "me".
    name_variants: list[str] = Field(min_length=1)
    office_address: list[str] = Field(default_factory=list)
    home_address: list[str] = private(default_factory=list)
    work_phone: str | None = None
    work_email: str | None = None
    homepage: str | None = None
    orcid: str | None = None
    google_scholar: str | None = None


# ---------------------------------------------------------------------------
# Education and training
# ---------------------------------------------------------------------------


class Education(Model):
    end: PartialDate  # date the degree was conferred (or program end)
    start: PartialDate | None = None  # for programs listed as a range
    degree: str | None = None  # "Ph.D."; omit for non-degree programs
    honors: str | None = None
    field: str
    advisors: list[str] = Field(default_factory=list)
    institution: str
    location: str | None = None


class Training(Dated):
    title: str  # "Research Fellow"
    department: str | None = None
    mentors: list[str] = Field(default_factory=list)
    institution: str
    location: str | None = None


# ---------------------------------------------------------------------------
# Appointments and positions
# ---------------------------------------------------------------------------

AppointmentKind = Literal[
    "faculty",  # Faculty Academic Appointments
    "hospital",  # Appointments at Hospitals/Affiliated Institutions
    "harvard_program",  # Faculty Membership in Harvard Initiatives, Programs, Centers, Institutes
    "other_professional",  # Other Professional Positions
    "leadership",  # Major Administrative Leadership Positions (grouped by scope)
]


class Appointment(Dated):
    kind: AppointmentKind
    title: str
    department: str | None = None
    division: str | None = None
    institution: str
    location: str | None = None
    voting: bool | None = None  # for appointments at other academic institutions
    effort: str | None = None  # level of effort, current roles only
    scope: Scope | None = None  # leadership positions only
    note: str | None = None  # e.g. "Internship", "non-academic"

    @model_validator(mode="after")
    def _scope_for_leadership(self) -> Appointment:
        if self.kind == "leadership" and self.scope is None:
            raise ValueError(
                "leadership positions need a scope (local/regional/national/international)"
            )
        return self


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class Committee(Dated):
    scope: Scope
    name: str
    institution: str | None = None  # host; omit when the name already says it (e.g. a meeting)
    roles: list[Role] = Field(default_factory=list)


class Society(Dated):
    name: str
    abbrev: str | None = None
    roles: list[Role] = Field(default_factory=list)


class GrantReview(Dated):
    organization: str  # e.g. "NIH", "Swiss Cancer Research Foundation"
    committee: str | None = None  # study section / review round
    membership: Literal["ad_hoc", "permanent"] | None = None
    roles: list[Role] = Field(default_factory=list)


class EditorialRole(Dated):
    role: str  # "Review Editor", "Topic Editor"
    publication: str
    note: str | None = None  # level of effort, if the role goes beyond the typical


class ConferenceReview(Dated):
    name: str  # full conference name
    abbrev: str | None = None  # "MICCAI"


class Editorial(Model):
    reviewer: list[str] = Field(default_factory=list)  # journals reviewed for (ad hoc)
    conference_reviewer: list[ConferenceReview] = Field(default_factory=list)
    roles: list[EditorialRole] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Honors
# ---------------------------------------------------------------------------


class Honor(Model):
    date: PartialDate
    end: PartialDate | None = None  # for honors awarded over a span (e.g. 2008-2011)
    name: str
    organization: str
    achievement: str | None = None  # if unclear from the name, e.g. "Top 1% of graduates"


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------


class Grant(Model):
    kind: Literal["research", "training", "unfunded"] = "research"
    status: Literal["funded", "submitted", "not_funded", "withdrawn"] = "funded"
    title: str
    agency: str  # "NIH/NINDS", "Example Research Foundation"
    mechanism: str | None = None  # "R01", "Transformative Scholar Award"
    number: str | None = None  # "R01-EX000001"
    nct: str | None = None  # clinical trial number
    role: str  # "Principal Investigator", "Co-Investigator", "Mentor"
    # PI(s) other than me, as surnames. Shown as "PI: X" for one name, "MPI: X, Y" for several.
    pi: list[str] = Field(default_factory=list)
    start: PartialDate | None = None  # funded period (proposed period if submitted)
    end: PartialDate | None = None
    nce_end: PartialDate | None = None  # no-cost extension end
    cycles: int | None = None  # number of funding cycles, if renewed
    submitted: PartialDate | None = None
    direct_costs: int | None = private(default=None)
    costs_note: str | None = private(default=None)  # e.g. "anticipated", "for my portion"
    description: str | None = None  # 1-2 sentences, intellectual contribution
    mentee: str | None = None  # mentee ID, for training/mentored trainee grants
    review: str | None = private(default=None)  # e.g. "Impact Score: 30, Percentile: 12"
    status_note: str | None = private(default=None)  # e.g. "JIT submitted, NOA pending"
    # When `status`/`review`/`status_note` were last confirmed (e.g. with the PI). Update the
    # three together; an old date means the entry needs checking.
    status_as_of: PartialDate | None = private(default=None)

    @model_validator(mode="after")
    def _dates(self) -> Grant:
        if self.status == "funded" and self.kind != "unfunded" and self.start is None:
            raise ValueError("a funded grant needs `start`")
        if self.start and self.end and self.end < self.start:
            raise ValueError(f"end {self.end} is before start {self.start}")
        return self


# ---------------------------------------------------------------------------
# Teaching and mentoring
# ---------------------------------------------------------------------------

TeachingKind = Literal[
    "course",  # Teaching of Students in Courses
    "trainee_teaching",  # Formal Teaching of Residents, Clinical Fellows and Research Fellows
    "clinical_supervision",  # Clinical Supervisory and Training Responsibilities
    "research_supervision",  # Research Supervisory and Training Responsibilities
    "peer_teaching",  # Formal Teaching of Peers (CME etc.)
]


class Teaching(Dated):
    kind: TeachingKind
    title: str  # course title, or type of responsibility
    institution: str | None = None  # university/hospital; courses are grouped under it
    school: str | None = None  # school/department within the institution
    audience: str | None = None  # type of student / trainee
    effort: str | None = None  # level of effort (contact hours)


MenteeCategory = Literal[
    "harvard_medical_student", "harvard_dental_student", "harvard_graduate_student",
    "harvard_undergraduate", "faculty", "postdoc", "clinical_trainee", "graduate_student",
    "research_staff", "non_harvard",
]


class Mentee(Dated):
    id: str  # Lastname_Given, e.g. "Novak_Mark"
    # as the CV shows it; omit to show `person` as "First Last". Only for a different form,
    # e.g. a nickname: "Sofia (Sofi) Rivera"
    name: str | None = None
    degrees: str | None = None  # "M.D., Ph.D."
    # Who the mentee is in data/people.yaml ("Last, Given"); links publications to mentees.
    person: PersonName

    @property
    def display_name(self) -> str:
        return self.name or first_last(self.person)
    category: MenteeCategory
    program: str | None = None  # for students: program/class
    current_position: str | None = None
    career_stage: str | None = None  # stage during the mentorship
    mentoring_role: str | None = None
    meetings: str | None = None  # e.g. "30-min weekly meetings"
    project: str | None = None
    accomplishments: str | None = None  # free text, added to the computed publication counts


# ---------------------------------------------------------------------------
# Innovations, community, clinical
# ---------------------------------------------------------------------------


class Fact(Model):
    """A number quoted in CV text. Text fields use it as {{name}} (the value) or
    {{name.as_of}} (its date, MM/YYYY), so updating it here updates every mention."""

    value: int | float | str
    as_of: PartialDate  # when the value was last checked
    about: str  # what it counts
    source: str | None = None  # where to get a fresh value


FactName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class Facts(RootModel[dict[FactName, Fact]]):
    root: dict[FactName, Fact] = Field(default_factory=dict)


class Innovation(Dated):
    kind: Literal["clinical", "teaching", "technological"]
    title: str
    description: str
    links: list[str] = Field(default_factory=list)
    patents: list[str] = Field(default_factory=list)


class CommunityItem(Dated):
    kind: Literal["activity", "material", "recognition"]
    title: str
    organization: str | None = None
    role: str | None = None
    sponsor: str | None = None
    description: str | None = None


class License(Model):
    date: PartialDate
    name: str


class Practice(Dated):
    activity: str
    location: str
    level: str  # level of activity


class Clinical(Model):
    licensure: list[License] = Field(default_factory=list)
    practice: list[Practice] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Registry: file name -> (model, shape). "list" files hold a YAML list of entries;
# "map" files hold a single mapping.
# ---------------------------------------------------------------------------

SECTION_FILES: dict[str, tuple[type[BaseModel], Literal["list", "map"]]] = {
    "profile.yaml": (Profile, "map"),
    "facts.yaml": (Facts, "map"),
    "education.yaml": (Education, "list"),
    "training.yaml": (Training, "list"),
    "appointments.yaml": (Appointment, "list"),
    "committees.yaml": (Committee, "list"),
    "societies.yaml": (Society, "list"),
    "grant_reviews.yaml": (GrantReview, "list"),
    "editorial.yaml": (Editorial, "map"),
    "honors.yaml": (Honor, "list"),
    "funding.yaml": (Grant, "list"),
    "teaching.yaml": (Teaching, "list"),
    "mentees.yaml": (Mentee, "list"),
    "innovations.yaml": (Innovation, "list"),
    "community.yaml": (CommunityItem, "list"),
    "clinical.yaml": (Clinical, "map"),
    "venues.yaml": (VenueInfo, "list"),
    "people.yaml": (Person, "list"),
}
