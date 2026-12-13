"""Numbers computed from the record, usable in CV text like the hand-kept ones in facts.yaml
({{name}} in section files, #facts.name.value in narrative.typ). Citation numbers come from the
latest OpenAlex snapshot and are absent until one exists. A name may not be both computed and in
facts.yaml (`acad validate` reports it)."""

from __future__ import annotations

import datetime as dt

from acad.db import Database
from acad.models.common import PartialDate
from acad.models.sections import Fact
from acad.stats.core import (
    KINDS,
    cited_works,
    h_index,
    i10_index,
    mentee_output,
    my_role,
)
from acad.stats.metrics import snapshots

SOURCE = "computed by acad from the record"


def computed_facts(db: Database, today: dt.date | None = None) -> dict[str, Fact]:
    today = today or dt.date.today()
    month = PartialDate.parse(f"{today.year}-{today.month:02d}")
    kinds = {k.key: k for k in KINDS}
    pubs = list(db.publications.values())

    def of(*keys: str) -> list:
        return [p for p in pubs if any(kinds[k].test(db, p) for k in keys)]

    papers = of("journal", "conference")
    out: dict[str, tuple[int, str]] = {
        "papers_total": (len(papers), "Journal and conference papers (accepted, in press or "
                                      "published)"),
        "papers_journal": (len(of("journal")), "Journal articles (accepted, in press or "
                                               "published)"),
        "papers_conference": (len(of("conference")), "Full conference papers"),
        "papers_first_author": (sum(my_role(db, p) == "first" for p in papers),
                                "Papers as first or co-first author"),
        "papers_senior_author": (sum(my_role(db, p) == "senior" for p in papers),
                                 "Papers as last or co-senior author"),
        "papers_lead_author": (sum(my_role(db, p) in ("first", "senior") for p in papers),
                               "Papers as first/co-first or last/co-senior author"),
        "preprints_unpublished": (len(of("preprint")), "Preprints whose paper is not out yet"),
        "abstracts_total": (len(of("abstract")), "Conference abstracts"),
        "manuscripts_under_review": (len(of("review")), "Manuscripts under review"),
        "mentees_total": (len(db.mentees), "Mentees, all time"),
        "mentees_current": (sum(m.is_current(today) for m in db.mentees), "Current mentees"),
        "mentee_papers": (len({i for m in db.mentees for i in mentee_output(db, m).ids
                               if db.publications[i] in papers}),
                          "Papers with a mentee as an author"),
    }
    facts = {k: Fact(value=v, as_of=month, about=about, source=SOURCE)
             for k, (v, about) in out.items()}

    snaps = snapshots(db.paths.metrics)
    if snaps:
        snap = snaps[-1]
        counts = [u.cited_by for u in cited_works(db, snap)]
        as_of = PartialDate.parse(snap.date.isoformat()[:7])
        src = f"OpenAlex snapshot {snap.date.isoformat()} (`acad metrics`)"
        for k, v, about in (("citations_total", sum(counts), "Citations (OpenAlex)"),
                            ("h_index", h_index(counts), "h-index (OpenAlex)"),
                            ("i10_index", i10_index(counts), "i10-index (OpenAlex)")):
            facts[k] = Fact(value=v, as_of=as_of, about=about, source=src)
    return facts
