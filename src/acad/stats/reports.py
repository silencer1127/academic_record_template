"""The statistics. Each function is one section of build/reports/stats.md and stats.html; add a
new statistic by adding a function decorated with @report."""

from __future__ import annotations

from collections import Counter

from acad.models.sections import Mentee
from acad.stats.core import (
    KINDS,
    Chart,
    Context,
    Section,
    Table,
    career_stages,
    cited_works,
    h_index,
    i10_index,
    mentee_output,
    my_role,
    report,
    stage_of,
    work_date,
)
from acad.stats.facts import computed_facts

ROLES = ("first", "middle", "senior")


@report
def authorship_by_stage(ctx: Context) -> Section:
    db = ctx.db
    stages = career_stages(db)
    counts: dict[tuple[str, str], Counter] = {}
    for p in db.publications.values():
        kind = next((k for k in KINDS if k.test(db, p)), None)
        role = my_role(db, p)
        if kind is None or role is None:
            continue
        stage = stage_of(stages, work_date(p, ctx.today))
        key = (stage.label if stage else "Before the first stage", kind.key)
        counts.setdefault(key, Counter())[role] += 1

    rows: list[list] = []
    labels = [s.label for s in stages]
    for s in stages:
        for k in KINDS:
            c = counts.get((s.label, k.key))
            if c:
                rows.append([s.label, s.span(), k.label, sum(c.values()),
                             c["first"], c["middle"], c["senior"]])
    totals = []
    for k in KINDS:
        c: Counter = Counter()
        for (_, kk), v in counts.items():
            if kk == k.key:
                c.update(v)
        totals.append([k.label, sum(c.values()), c["first"], c["middle"], c["senior"]])

    papers = {r: [sum(counts.get((s, k), Counter())[r] for k in ("journal", "conference"))
                  for s in labels] for r in ROLES}
    short = [s.split(",")[0] for s in labels]
    return Section(
        "authorship", "Authorship by career stage",
        "Your position in the author list (first or co-first; middle; last or co-senior), by "
        "the career stage when the work appeared (papers: online date, else published; "
        "abstracts: meeting date; manuscripts: submission date). Stages come from "
        "education.yaml, training.yaml and the faculty appointments.",
        tables=[
            Table(["Stage", "Period", "Kind", "Total", "First", "Middle", "Senior"], rows,
                  numeric={3, 4, 5, 6}),
            Table(["Kind", "Total", "First", "Middle", "Senior"], totals, "All stages",
                  numeric={1, 2, 3, 4}),
        ],
        charts=[Chart("Journal and conference papers by stage", short,
                      {r.capitalize(): [float(v) for v in papers[r]] for r in ROLES})],
    )


def _period(m: Mentee) -> str:
    ps = m.all_periods()
    a = min(p.start for p in ps)
    ends = [p.end for p in ps]
    b = "now" if any(e is None for e in ends) else str(max(e for e in ends if e))
    return f"{a}\u00a0–\u00a0{b}"


@report
def mentee_output_report(ctx: Context) -> Section:
    db = ctx.db
    rows = []
    total = Counter()
    for m in db.mentees:
        o = mentee_output(db, m)
        rows.append([m.display_name, m.category.replace("_", " "), _period(m), o.papers,
                     o.first_author, o.abstracts, o.preprints, o.submitted, o.in_prep])
        total.update({"papers": o.papers, "first": o.first_author, "abstracts": o.abstracts,
                      "preprints": o.preprints, "submitted": o.submitted,
                      "in_prep": o.in_prep, "with_papers": o.papers > 0})
    current = sum(m.is_current(ctx.today) for m in db.mentees)
    return Section(
        "mentees", "Mentee output",
        f"{len(db.mentees)} mentees ({current} current), {total['with_papers']} with at least "
        "one paper. Counted from publications where the mentee's author entry has "
        "`mentee: true` (the same counts as the CV's mentee section). Papers: journal and "
        "conference papers accepted, in press or published; preprints: paper not out yet.",
        tables=[Table(["Mentee", "Category", "Period", "Papers", "As first author", "Abstracts",
                       "Preprints", "Under review", "In preparation"], rows,
                      numeric={3, 4, 5, 6, 7, 8})],
    )


@report
def citations(ctx: Context) -> Section:
    snap = ctx.latest
    if snap is None:
        return Section("citations", "Citations",
                       "No citation snapshot yet: run `acad metrics` to take one from OpenAlex.")
    db = ctx.db
    units = cited_works(db, snap)
    counts = [u.cited_by for u in units]
    prev = ctx.previous
    prev_units = {u.id: u.cited_by for u in cited_works(db, prev)} if prev else {}
    total = sum(counts)
    summary = [["Works counted (published papers and unpublished preprints)", len(units)],
               ["Citations", total],
               ["h-index", h_index(counts)],
               ["i10-index", i10_index(counts)]]
    if prev:
        summary.append([f"Citations since {prev.date.isoformat()}",
                        total - sum(prev_units.values())])
    a = snap.author
    if a:
        summary += [["OpenAlex profile: works", a.get("works")],
                    ["OpenAlex profile: citations", a.get("cited_by")],
                    ["OpenAlex profile: h-index", a.get("h_index")],
                    ["OpenAlex profile: i10-index", a.get("i10_index")]]

    years: Counter = Counter()
    for u in units:
        years.update(u.by_year)
    span = sorted(y for y in years if y <= ctx.today.year)
    chart_years = list(range(span[0], span[-1] + 1)) if span else []

    rows = []
    for u in units:
        p = db.publications[u.id]
        change = u.cited_by - prev_units[u.id] if prev and u.id in prev_units else None
        rows.append([u.id, p.year, p.type.replace("_", " "), u.cited_by,
                     change, ", ".join(u.merged) or None])
    cols = ["ID", "Year", "Type", "Citations", f"Since {prev.date}" if prev else "Change",
            "Preprint counts added"]
    tables = [Table(["", "Value"], summary, f"Snapshot of {snap.date.isoformat()}",
                    "Our numbers count each work once: a preprint's citations are added to its "
                    "paper's (unless OpenAlex already merged the two); abstracts are left out. "
                    "OpenAlex's profile counts everything it attributes to your ORCID, so it "
                    "can differ.", numeric={1}),
              Table(cols, rows, "Per work", numeric={1, 3, 4})]
    if snap.not_found:
        tables.append(Table(["ID"], [[i] for i in snap.not_found], "Not found in OpenAlex"))
    return Section(
        "citations", "Citations",
        f"From OpenAlex snapshots in data/metrics/ ({len(ctx.snapshots)} so far; latest "
        f"{snap.date.isoformat()}). OpenAlex usually counts somewhat lower than Google Scholar.",
        tables=tables,
        charts=[Chart("Citations by year", [str(y) for y in chart_years],
                      {"Citations": [float(years.get(y, 0)) for y in chart_years]},
                      "The current year is partial.")] if chart_years else [],
    )


@report
def narrative_numbers(ctx: Context) -> Section:
    facts = computed_facts(ctx.db, ctx.today)
    rows = [[f"{{{{{k}}}}}", f.value, f.about, str(f.as_of)] for k, f in facts.items()]
    return Section(
        "facts", "Numbers for the CV text",
        "Computed from the record; use them in CV text like the numbers in facts.yaml: "
        "`{{name}}` in a section file, `#facts.name.value` in narrative.typ. They update "
        "themselves at every build.",
        tables=[Table(["Placeholder", "Value", "What", "As of"], rows, numeric={1})],
    )
