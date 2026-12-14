"""Command-line entry point: `acad ...`."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from acad import __version__
from acad.paths import NotARecord, Paths

app = typer.Typer(
    help="Academic record: one database, every output.",
    no_args_is_help=True,
    add_completion=False,
)

RootOption = Annotated[
    Path | None,
    typer.Option("--root",
                 help="Record folder to use instead of the one around the current folder.",
                 exists=True, file_okay=False, resolve_path=True),
]


def run() -> None:
    """The `acad` command: the app, with a plain message instead of a traceback when the
    current folder is not inside a record."""
    try:
        app()
    except NotARecord as err:
        typer.echo(str(err), err=True)
        raise SystemExit(1) from None


@app.callback()
def main() -> None:
    """Academic record: one database, every output."""
    # An explicit callback keeps `acad` a command group even while it has few commands.


@app.command()
def info(root: RootOption = None) -> None:
    """Show the tool version and where the record's folders are."""
    paths = Paths(root)
    typer.echo(f"acad {__version__}")
    for name in ("root", "data", "files", "build", "cv"):
        path = getattr(paths, name)
        status = "ok" if path.exists() else "missing"
        typer.echo(f"  {name:<8} {path}  [{status}]")


@app.command()
def init(
    folder: Annotated[Path, typer.Argument(help="Folder for the new record (created if needed).")],
    example: Annotated[bool, typer.Option(
        "--example", help="Start from the example record instead of an empty one.")] = False,
) -> None:
    """Create a record folder: data/, cv/harvard/, schemas for the editor, .gitignore."""
    from acad.init import InitError
    from acad.init import init as run_init

    try:
        files = run_init(folder, example)
    except InitError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(code=1) from None
    root = folder.resolve()
    typer.echo(f"wrote {len(files)} files in {root}")
    typer.echo(f"next: cd {folder}, edit data/profile.yaml, then `acad validate`")


@app.command()
def validate(
    root: RootOption = None,
    strict: Annotated[bool, typer.Option(help="Treat warnings as failures.")] = False,
) -> None:
    """Check the database: schema, IDs, cross-references, and files/ layout."""
    from acad.db import Database
    from acad.validate import validate as run_checks

    paths = Paths(root)
    db = Database.load(paths)
    issues = run_checks(db)
    errors = [i for i in issues if i.level == "error"]
    warnings = [i for i in issues if i.level == "warning"]

    for issue in sorted(issues, key=lambda i: (i.where(paths.root), i.level)):
        color = typer.colors.RED if issue.level == "error" else typer.colors.YELLOW
        tag = typer.style(issue.level.upper(), fg=color, bold=True)
        typer.echo(f"{tag} {issue.where(paths.root)}: {issue.message}")

    counts = (f"{len(db.publications)} publications, {len(db.talks)} talks, "
              f"{sum(1 for v in db.sections.values() if v)} section files")
    typer.echo(f"\n{counts} — {len(errors)} errors, {len(warnings)} warnings")
    if errors or (strict and warnings):
        raise typer.Exit(code=1)


files_app = typer.Typer(help="Per-record PDFs in files/<ID>/.", no_args_is_help=True)
app.add_typer(files_app, name="files")


@files_app.command("missing")
def files_missing(
    root: RootOption = None,
    variant: Annotated[str | None, typer.Option(
        help="Only this variant: publisher, author, pmc, abstract, poster.")] = None,
    pub_type: Annotated[str | None, typer.Option(
        "--type", help="Only this record type, e.g. journal_article, abstract.")] = None,
) -> None:
    """List records lacking expected PDFs, including what the website's PDF icon needs
    (publisher.pdf for gold; author.pdf, else pmc.pdf, for green after the embargo). Also writes
    build/reports/missing-files.md/.csv with download links."""
    from typing import get_args

    from acad.db import Database
    from acad.files import SOURCE_VARIANTS, missing_files, write_missing_reports
    from acad.models.publication import PubType

    if variant and variant not in SOURCE_VARIANTS:
        raise typer.BadParameter(f"choose from {', '.join(SOURCE_VARIANTS)}",
                                 param_hint="--variant")
    if pub_type and pub_type not in get_args(PubType):
        raise typer.BadParameter(f"choose from {', '.join(get_args(PubType))}",
                                 param_hint="--type")
    paths = Paths(root)
    rows = missing_files(Database.load(paths), variant, pub_type)
    width = max((len(r.id) for r in rows), default=2)
    for r in rows:
        files = ", ".join([*r.missing, *(f"{w} (warning)" for w in r.warnings)])
        typer.echo(f"{r.id:<{width}}  {r.year or '':<4}  {files}")
    written = write_missing_reports(rows, paths.build / "reports")
    typer.echo(f"\n{sum(len(r.missing) for r in rows)} files missing, "
               f"{sum(len(r.warnings) for r in rows)} warnings; details and download links in "
               f"{', '.join(str(p.relative_to(paths.root)) for p in written)}")


build_app = typer.Typer(help="Build outputs into build/.", no_args_is_help=True)
app.add_typer(build_app, name="build")


@build_app.command("cv")
def build_cv(
    which: Annotated[str, typer.Argument(help="Which CV: harvard.")] = "harvard",
    root: RootOption = None,
    date: Annotated[str | None, typer.Option(
        help="Date Prepared as YYYY-MM-DD (default: today).")] = None,
    data_only: Annotated[bool, typer.Option(
        "--data-only", help="Write the JSON data but don't run Typst.")] = False,
) -> None:
    """Build the CV: build/cv/<which>-data.json, then build/cv/<which>.pdf with Typst."""
    import datetime as dt
    import shutil
    import subprocess

    from acad.db import Database
    from acad.outputs.harvard import HarvardCV, load_config, write_data
    from acad.validate import validate as run_checks

    if which != "harvard":
        raise typer.BadParameter("only 'harvard' exists for now", param_hint="WHICH")
    paths = Paths(root)
    db = Database.load(paths)
    errors = [i for i in run_checks(db) if i.level == "error"]
    if errors:
        typer.echo(f"{len(errors)} validation errors; run `acad validate` first.", err=True)
        raise typer.Exit(code=1)
    cv_dir = paths.root / "cv" / which
    today = dt.date.fromisoformat(date) if date else None
    cv = HarvardCV(db, load_config(cv_dir / "config.yaml"), today, cv_dir)
    data = write_data(cv, paths.build / "cv" / f"{which}-data.json")
    typer.echo(f"wrote {data.relative_to(paths.root)}")
    if data_only:
        return
    typst = shutil.which("typst")
    if typst is None:
        typer.echo("typst not found; install it with `brew install typst`.", err=True)
        raise typer.Exit(code=1)
    from acad.assets import cv_layout, fonts

    pdf = paths.build / "cv" / f"{which}.pdf"
    # Typst reads only inside --root, so the layout (shipped with the tool unless the record has
    # its own cv/<which>/main.typ) is copied next to the data first
    layout = paths.build / "cv" / f"{which}-main.typ"
    shutil.copyfile(cv_layout(paths, which), layout)
    cmd = [typst, "compile", "--root", str(paths.root), "--font-path", str(fonts(paths)),
           "--ignore-system-fonts", "--input", f"data=/{data.relative_to(paths.root).as_posix()}",
           str(layout), str(pdf)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or result.stderr.strip():
        typer.echo(result.stderr, err=True)
    if result.returncode != 0:
        raise typer.Exit(code=1)
    typer.echo(f"wrote {pdf.relative_to(paths.root)}")


@build_app.command("pdfs")
def build_pdfs(
    ids: Annotated[list[str] | None, typer.Argument(
        help="Only these record IDs (default: every published paper).")] = None,
    root: RootOption = None,
    force: Annotated[bool, typer.Option(
        "--force", help="Rebuild every file, even if its source has not changed.")] = False,
    date: Annotated[str | None, typer.Option(
        help="Pretend today is this date (YYYY-MM-DD), e.g. to preview an embargo ending.")
    ] = None,
) -> None:
    """Web PDFs: what each paper's PDF icon opens. Hosted files (with the notice on green
    author copies, compressed) go to build/web/pdfs/, the manifest to build/web/pdfs.json, the
    report to build/reports/web-pdfs.md."""
    import datetime as dt
    import shutil

    from acad.db import Database
    from acad.outputs.webpdfs import MB, build, ghostscript, report

    paths = Paths(root)
    db = Database.load(paths)
    unknown = [i for i in ids or [] if i not in db.publications]
    if unknown:
        raise typer.BadParameter(f"unknown IDs: {', '.join(unknown)}", param_hint="IDS")
    gs = shutil.which("gs")
    if gs is None:
        typer.echo("ghostscript not found; install it with `brew install ghostscript`.",
                   err=True)
        raise typer.Exit(code=1)
    today = dt.date.fromisoformat(date) if date else None
    result = build(db, paths.build / "web", today, ids, force, ghostscript(gs),
                   shutil.which("typst"))
    rep = report(result, paths.build / "reports" / "web-pdfs.md")
    hosted = [e for e in result.entries if e.file]
    typer.echo(f"{len(hosted)} hosted ({sum(e.size or 0 for e in hosted) / MB:.1f} MB), "
               f"{len(result.built)} rebuilt, {len(result.removed)} removed; "
               f"{sum(1 for e in result.entries if not e.file and e.url)} link to PMC, "
               f"{sum(1 for e in result.entries if not e.icon)} without an icon")
    for rid, err in sorted(result.errors.items()):
        typer.echo(typer.style(f"FAILED {rid}: {err}", fg=typer.colors.RED), err=True)
    for rid, stamp in sorted(result.stamps.items()):
        typer.echo(typer.style(f"STAMP {rid}: {stamp}", fg=typer.colors.YELLOW))
    for rid, what in sorted(result.preprints.items()):
        typer.echo(typer.style(f"PREPRINT {rid}: author.pdf is the preprint ({what}); replace "
                               "it if you find the accepted manuscript", fg=typer.colors.YELLOW))
    n_needs = sum(len(v) for v in result.needs.values())
    if n_needs:
        typer.echo(f"{n_needs} files still needed for the PDF icon (`acad files missing`)")
    for rid, day in result.ending:
        typer.echo(f"embargo ends {day.isoformat()}: {rid} (rebuild after that date)")
    typer.echo(f"report: {rep.relative_to(paths.root)}")
    if result.errors:
        raise typer.Exit(code=1)


@build_app.command("md")
def build_md(
    ids: Annotated[list[str] | None, typer.Argument(
        help="Only these record IDs (default: every paper in the corpus).")] = None,
    root: RootOption = None,
    force: Annotated[bool, typer.Option(
        "--force", help="Convert again even if the source PDF has not changed.")] = False,
    formulas: Annotated[bool, typer.Option(
        "--formulas/--no-formulas",
        help="Convert papers with equations a second time to get them as LaTeX (slow: about "
             "30 s per equation, once).")] = True,
    list_only: Annotated[bool, typer.Option(
        "--list", help="Only list what would be converted.")] = False,
) -> None:
    """Full text as markdown for LLMs: files/<ID>/fulltext.md for published papers and
    unpublished preprints (docling; needs `uv sync --extra pdf2md`). Only new or changed PDFs
    are converted, so an interrupted run resumes. Report: build/reports/fulltext.md."""
    from acad.db import Database
    from acad.outputs.fulltext import (
        FILENAME,
        Docling,
        docling_available,
        fingerprint,
        key,
        plan,
        read_header,
        report,
    )
    from acad.outputs.fulltext import build as build_fulltext

    paths = Paths(root)
    db = Database.load(paths)
    unknown = [i for i in ids or [] if i not in db.publications]
    if unknown:
        raise typer.BadParameter(f"unknown IDs: {', '.join(unknown)}", param_hint="IDS")
    if list_only:
        todo = plan(db, ids)
        for pub, p in todo:
            folder = paths.files / pub.id
            if p.source is None:
                state = f"waiting for {p.wanted}"
            else:
                old = read_header(folder / FILENAME)
                fresh = old and old.get("key") == key(fingerprint(folder / f"{p.source}.pdf"))
                state = f"{p.source}.pdf, " + ("unchanged" if fresh and not force
                                               else "to convert")
            typer.echo(f"{pub.id}: {state}")
        typer.echo(f"{len(todo)} papers in the corpus")
        return
    if not docling_available():
        typer.echo(
            "docling is not installed in this acad's environment. If you ran `acad`, "
            "reinstall it with the extra: uv tool install --force "
            "\"acad[pdf2md] @ git+https://github.com/silencer1127/academic_record_template\". "
            "If you ran `uv run acad`, run `uv sync --extra pdf2md` first.",
            err=True,
        )
        raise typer.Exit(code=1)
    result = build_fulltext(db, Docling, ids, force, formulas,
                            progress=lambda m: typer.echo(m))
    rep = report(result, paths.build / "reports" / "fulltext.md")
    typer.echo(f"{len(result.of('converted'))} converted, {len(result.of('unchanged'))} "
               f"unchanged, {len(result.of('waiting'))} waiting for a PDF, "
               f"{len(result.removed)} removed")
    for item in result.of("failed"):
        typer.echo(typer.style(f"FAILED {item.id}: {item.note}", fg=typer.colors.RED), err=True)
    typer.echo(f"report: {rep.relative_to(paths.root)}")
    if result.of("failed"):
        raise typer.Exit(code=1)


@build_app.command("web")
def build_web(root: RootOption = None) -> None:
    """Website data: build/web/publications.json (papers, preprints, theses; no abstracts,
    manuscripts or private fields). PDF icons come from build/web/pdfs.json (`acad build
    pdfs`)."""
    from acad.db import Database
    from acad.outputs.web import build

    paths = Paths(root)
    result = build(Database.load(paths), paths.build / "web")
    kinds = ", ".join(f"{n} {t}" for t, n in sorted(result.by_type.items()))
    typer.echo(f"{result.count} records ({kinds}) → {result.path.relative_to(paths.root)}")
    if result.pdfs_missing:
        typer.echo(typer.style("build/web/pdfs.json not found: no PDF icons. Run `acad build "
                               "pdfs` first.", fg=typer.colors.YELLOW))
    else:
        typer.echo(f"PDF icons from build/web/pdfs.json (built {result.pdfs_generated})")


SinceOption = Annotated[str | None, typer.Option(
    help="Only works that appeared on or after this date (YYYY-MM-DD), for incremental "
         "imports.")]


def _bib(flavor: str, root: Path | None, since: str | None) -> None:
    import datetime as dt

    from acad.db import Database
    from acad.outputs.bibtex import bibliography

    paths = Paths(root)
    db = Database.load(paths)
    day = dt.date.fromisoformat(since) if since else None
    text, chosen = bibliography(list(db.publications.values()), flavor, day)  # type: ignore[arg-type]
    out = paths.build / flavor / "works.bib"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    kinds: dict[str, int] = {}
    for p in chosen:
        kinds[p.type] = kinds.get(p.type, 0) + 1
    detail = ", ".join(f"{n} {t}" for t, n in sorted(kinds.items()))
    typer.echo(f"{len(chosen)} works ({detail}) → {out.relative_to(paths.root)}")


@build_app.command("orcid")
def build_orcid(root: RootOption = None, since: SinceOption = None) -> None:
    """BibTeX for ORCID's import (ASCII, LaTeX escapes): build/orcid/works.bib. Published
    journal articles and conference papers, posted preprints, theses; no abstracts."""
    _bib("orcid", root, since)


@build_app.command("zotero")
def build_zotero(root: RootOption = None, since: SinceOption = None) -> None:
    """BibTeX for Zotero's import (UTF-8, standard fields): build/zotero/works.bib. Same works
    as the ORCID file."""
    _bib("zotero", root, since)


@build_app.command("llm")
def build_llm(root: RootOption = None) -> None:
    """LLM corpus: build/llm/index.md (every work with its citation) and build/llm/papers/
    (the fulltext.md files from `acad build md`)."""
    from acad.db import Database
    from acad.outputs.llm import build

    paths = Paths(root)
    result = build(Database.load(paths), paths.build / "llm")
    typer.echo(f"{result.works} works in index.md, {len(result.papers)} full texts → "
               f"{result.out.relative_to(paths.root)}")
    if result.missing:
        typer.echo(typer.style(f"{len(result.missing)} papers have no fulltext.md yet (run "
                               f"`acad build md`): {', '.join(result.missing)}",
                               fg=typer.colors.YELLOW))


@build_app.command("stats")
def build_stats(
    root: RootOption = None,
    date: Annotated[str | None, typer.Option(
        help="Pretend today is this date (YYYY-MM-DD).")] = None,
) -> None:
    """Statistics: build/reports/stats.md and stats.html (authorship by career stage, mentee
    output, citations from the latest `acad metrics` snapshot, numbers for the CV text)."""
    import datetime as dt

    from acad.db import Database
    from acad.stats.core import Context, run_all
    from acad.stats.metrics import snapshots
    from acad.stats.writers import html, markdown

    paths = Paths(root)
    db = Database.load(paths)
    today = dt.date.fromisoformat(date) if date else dt.date.today()
    ctx = Context(db, today, snapshots(paths.metrics))
    sections = run_all(ctx)
    out = paths.build / "reports"
    out.mkdir(parents=True, exist_ok=True)
    (out / "stats.md").write_text(markdown(sections, today), encoding="utf-8")
    name = db.profile.name if db.profile else ""
    (out / "stats.html").write_text(html(sections, today, name), encoding="utf-8")
    typer.echo(f"{len(sections)} sections → build/reports/stats.md, build/reports/stats.html")
    if ctx.latest is None:
        typer.echo(typer.style("No citation snapshot yet: run `acad metrics` for the citation "
                               "section.", fg=typer.colors.YELLOW))
    else:
        typer.echo(f"citations from the snapshot of {ctx.latest.date.isoformat()}")


@build_app.command("all")
def build_all(
    root: RootOption = None,
    md: Annotated[bool, typer.Option(
        "--md", help="Also convert new or changed PDFs to markdown first (needs the pdf2md "
                     "extra; slow for papers with equations).")] = False,
) -> None:
    """Every offline output in dependency order: Harvard CV (stops on validation errors), web
    PDFs, website JSON, ORCID and Zotero BibTeX, statistics, LLM corpus. Nothing here goes
    online: run `acad enrich` / `acad metrics` before, and `acad sync-web` after, yourself."""
    steps: list[tuple[str, object]] = [
        ("Harvard CV", lambda: build_cv("harvard", root, None, False)),
        ("Web PDFs", lambda: build_pdfs(None, root, False, None)),
        ("Website JSON", lambda: build_web(root)),
        ("ORCID BibTeX", lambda: build_orcid(root, None)),
        ("Zotero BibTeX", lambda: build_zotero(root, None)),
        ("Statistics", lambda: build_stats(root, None)),
    ]
    if md:
        steps.append(("Full-text markdown", lambda: build_md(None, root, False, True, False)))
    steps.append(("LLM corpus", lambda: build_llm(root)))
    for title, step in steps:
        typer.echo(typer.style(f"== {title}", bold=True))
        step()  # type: ignore[operator]
    typer.echo(typer.style("all built; next: `acad sync-web --dest <website folder>` to "
                           "publish", bold=True))


@app.command()
def metrics(root: RootOption = None) -> None:
    """Take a citation snapshot from OpenAlex: data/metrics/openalex-<today>.yaml (per-work
    citation counts by year, and OpenAlex's author profile via the ORCID in profile.yaml)."""
    from acad.db import Database
    from acad.enrich.http import Http
    from acad.stats.metrics import fetch, save

    paths = Paths(root)
    db = Database.load(paths)
    http = Http(paths.root, refresh=True)  # counts change daily: never answer from the cache
    snap = fetch(db, http, progress=lambda m: typer.echo(f"OpenAlex: {m}"))
    path = save(snap, paths.metrics)
    total = sum(w.cited_by for w in snap.works.values())
    typer.echo(f"{len(snap.works)} works, {total} citations in all (before merging preprints "
               f"with their papers) → {path.relative_to(paths.root)}")
    if snap.author:
        typer.echo(f"OpenAlex profile: {snap.author.get('cited_by')} citations, h-index "
                   f"{snap.author.get('h_index')}")
    if snap.not_found:
        typer.echo(typer.style(f"not found in OpenAlex: {', '.join(snap.not_found)}",
                               fg=typer.colors.YELLOW))


@app.command("sync-web")
def sync_web(
    dest: Annotated[Path, typer.Option(
        help="Folder in the website repository that receives publications.json.",
        file_okay=False, resolve_path=True)],
    pdf_dir: Annotated[Path | None, typer.Option(
        help="Folder for the PDFs (default: <dest>/pdfs).", file_okay=False,
        resolve_path=True)] = None,
    root: RootOption = None,
    write: Annotated[bool, typer.Option(
        "--write", help="Copy and remove (default: only list what would change).")] = False,
) -> None:
    """Copy build/web/publications.json and the hosted PDFs into the website repository; PDFs
    no longer hosted are removed from its PDF folder. Lists the changes unless --write."""
    from acad.outputs.web import sync_apply, sync_plan

    paths = Paths(root)
    src = paths.build / "web"
    if not (src / "publications.json").is_file():
        typer.echo("build/web/publications.json not found; run `acad build web` first.",
                   err=True)
        raise typer.Exit(code=1)
    if not dest.is_dir():
        typer.echo(f"{dest} does not exist.", err=True)
        raise typer.Exit(code=1)
    plan = sync_plan(src, dest, pdf_dir or dest / "pdfs")
    for a, b in plan.copy:
        typer.echo(f"copy   {a.relative_to(paths.root)} → {b}")
    for f in plan.remove:
        typer.echo(f"remove {f}")
    typer.echo(f"{len(plan.copy)} to copy, {len(plan.remove)} to remove, {plan.same} unchanged")
    if write:
        sync_apply(plan)
        typer.echo("done")
    elif plan.copy or plan.remove:
        typer.echo("nothing written; add --write to apply")


@app.command()
def enrich(
    ids: Annotated[list[str] | None, typer.Argument(help="Record IDs (default: all).")] = None,
    root: RootOption = None,
    write: Annotated[bool, typer.Option(
        "--write", help="Write the fills and refinements (default: report only).")] = False,
    refresh: Annotated[bool, typer.Option(
        "--refresh", help="Ask the services again instead of using build/cache/.")] = False,
    take: Annotated[list[str] | None, typer.Option(
        "--take", help="Adopt Crossref's title or authors for the named IDs (repeatable).")
    ] = None,
) -> None:
    """Fill empty fields from Crossref and NCBI (dates, volume, pages, PMID, ...). Never
    overwrites: conflicts are reported in build/reports/enrich.md for you to fix by hand."""
    from acad.db import Database
    from acad.enrich.enrich import apply, gather, report
    from acad.enrich.http import Http

    paths = Paths(root)
    db = Database.load(paths)
    take = tuple(take or ())
    if take and not ids:
        raise typer.BadParameter("--take needs explicit record IDs", param_hint="--take")
    bad = [t for t in take if t not in ("title", "authors")]
    if bad:
        raise typer.BadParameter("choose title or authors", param_hint="--take")
    unknown = [i for i in ids or [] if i not in db.publications]
    if unknown:
        raise typer.BadParameter(f"unknown IDs: {', '.join(unknown)}", param_hint="IDS")
    http = Http(paths.root, refresh=refresh)

    import sys

    def progress(i: int, n: int, rid: str) -> None:
        if sys.stdout.isatty():
            typer.echo(f"\r[{i}/{n}] {rid:<60}", nl=False)

    try:
        changes = gather(db, http, ids, progress, take)
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if sys.stdout.isatty():
        typer.echo("\r" + " " * 70 + "\r", nl=False)
    written = apply(db, changes) if write else []
    path = report(changes, paths.build / "reports" / "enrich.md", bool(write))
    kinds = {k: sum(c.kind == k for c in changes) for k in ("fill", "refine", "conflict", "check")}
    typer.echo(f"{kinds['fill']} fills, {kinds['refine']} refinements, {kinds['conflict']} "
               f"conflicts, {kinds['check']} checks; wrote {path.relative_to(paths.root)}")
    if write:
        typer.echo(f"updated {len(written)} records; run `acad validate` to check")


venues_app = typer.Typer(help="Journals and conferences, with their OA policy (data/venues.yaml).",
                         no_args_is_help=True)
app.add_typer(venues_app, name="venues")


@venues_app.command("sync")
def venues_sync(root: RootOption = None) -> None:
    """Add every journal and conference series used in the records to data/venues.yaml."""
    from acad.db import Database
    from acad.enrich.http import Http
    from acad.enrich.sources import crossref
    from acad.venues import append, missing, new_entries

    paths = Paths(root)
    db = Database.load(paths)
    http = Http(paths.root)
    issns: dict[str, list[str]] = {}
    try:
        for pubs in missing(db).values():
            for pub in pubs:
                if pub.ids.doi:
                    found = crossref(http, pub.ids.doi)
                    if found and found.issn:
                        issns[pub.id] = found.issn
    except RuntimeError as exc:
        typer.echo(f"{exc}; adding venues without ISSNs", err=True)
    entries = new_entries(db, issns)
    if entries:
        append(db, entries)
    for e in entries:
        typer.echo(f"  + {e['kind']:<10} {e['name']}")
    typer.echo(f"added {len(entries)} venues to data/venues.yaml")


@venues_app.command("fetch")
def venues_fetch(
    names: Annotated[list[str] | None, typer.Argument(help="Venue names (default: all).")] = None,
    root: RootOption = None,
    refresh: Annotated[bool, typer.Option(
        "--refresh", help="Ask the services again instead of using build/cache/.")] = False,
) -> None:
    """Read each venue's policy from its Open Policy Finder `policy_url` and OpenAlex, and fill
    publisher, issn, model, oa_default and embargo_default where empty. Run it now and then with
    --refresh to see which policies changed. Papers are never changed. Report:
    build/reports/venues.md."""
    from acad.db import Database
    from acad.enrich.http import Http
    from acad.venues import fetch, report

    paths = Paths(root)
    db = Database.load(paths)
    try:
        rows = fetch(db, Http(paths.root, refresh=refresh), names)
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    path = report(rows, paths.build / "reports" / "venues.md")
    no_url = sum(1 for r in rows if not r.policy_url)
    changed = sum(1 for r in rows if r.changes)
    typer.echo(f"{len(rows)} venues, {no_url} without policy_url, {changed} with a changed "
               f"policy; wrote "
               f"{path.relative_to(paths.root)}")


people_app = typer.Typer(help="People's names: one spelling per person (data/people.yaml).",
                         no_args_is_help=True)
app.add_typer(people_app, name="people")


@people_app.command("show")
def people_show(
    query: Annotated[str, typer.Argument(
        help='Part of a name ("Doe"), or a full "Last, Given" name to see how it matches.')],
    root: RootOption = None,
    records: Annotated[bool, typer.Option(
        "--records", help="List the records of correctly spelled names too.")] = False,
) -> None:
    """Show the people whose name contains QUERY: their entry in data/people.yaml, every
    spelling of them in the records with the number of records, and spellings nobody in the
    file owns yet. Accents and case are ignored: "muller" finds "Müller"."""
    from acad.db import Database
    from acad.people import show

    db = Database.load(Paths(root))
    for line in show(db, query, all_records=records):
        typer.echo(line)


@people_app.command("check")
def people_check(root: RootOption = None) -> None:
    """Go through every name `acad validate` warns about and decide, one at a time: correct
    the records to a person in people.yaml, add a new person, make the name a person's new
    spelling (as `rename`), type the spelling, or skip. Names people.yaml already knows how to
    write are offered first, all at once. Each choice is written at once (undo: git)."""
    from acad.db import Database
    from acad.peopleedit import run_check

    paths = Paths(root)

    def ask(question: str, default: str) -> str:
        return str(typer.prompt(question, default=default, show_default=True))

    done = run_check(lambda: Database.load(paths), ask, typer.echo)
    typer.echo(f"\n{done['corrected']} corrected, {done['added']} added, {done['renamed']} "
               f"renamed, {done['skipped']} skipped; run `acad validate` to check")


@people_app.command("rename")
def people_rename(
    old: Annotated[str, typer.Argument(help='The person\'s spelling now: "Last, Given".')],
    new: Annotated[str, typer.Argument(
        help="The new spelling; another person's name merges the two.")],
    root: RootOption = None,
    write: Annotated[bool, typer.Option(
        "--write", help="Write the change (default: only show it).")] = False,
    no_fix: Annotated[bool, typer.Option(
        "--no-fix", help="Don't keep the old spelling under `fix` (it was a typo).")] = False,
) -> None:
    """Change a person's spelling in data/people.yaml and in every record and section file
    that writes it (mentees, education, training, grant PI surnames). The old spelling is kept
    under `fix`, so it is corrected if it comes back. Renaming to another person's name merges
    the two people."""
    from acad.db import Database
    from acad.peopleedit import PeopleError, apply_rename, plan_rename

    paths = Paths(root)
    db = Database.load(paths)
    try:
        r = plan_rename(db, old, new, remember=not no_fix)
    except PeopleError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    action = f"merge {r.old.name!r} into {r.into.name!r}" if r.into else \
        f"rename {r.old.name!r} to {r.new!r}"
    typer.echo(action + (f" (keeping {r.old.name!r} under fix)" if r.remember else ""))
    for occ, target in r.changes:
        typer.echo(f"  {occ.record:<45} {occ.field:<22} {occ.name} -> {occ.written(target)}")
    typer.echo(f"{len(r.changes)} place(s) in "
               f"{len({o.record for o, _ in r.changes})} file(s)")
    if write:
        apply_rename(db, r)
        typer.echo("written; run `acad validate`")
    else:
        typer.echo("preview only: add --write to write")


@people_app.command("seed")
def people_seed(
    root: RootOption = None,
    apply_: Annotated[bool, typer.Option(
        "--apply", help="Read the edited sheet and show what would change.")] = False,
    write: Annotated[bool, typer.Option(
        "--write", help="With --apply: write data/people.yaml and correct the records.")] = False,
    force: Annotated[bool, typer.Option(
        "--force", help="Overwrite an existing review sheet.")] = False,
) -> None:
    """First-time setup of data/people.yaml. Without options: group the names in the records
    into people and write the review sheet build/people/seed.yaml. --apply: check the sheet and
    list the corrections (build/reports/people-seed.md); --apply --write: write the people file
    and correct the records."""
    from acad.db import Database
    from acad.peopleseed import (
        REPORT,
        SHEET,
        SeedError,
        apply,
        ensure_empty,
        plan,
        read_sheet,
        report,
        write_sheet,
    )

    paths = Paths(root)
    db = Database.load(paths)
    sheet = paths.root / SHEET
    try:
        ensure_empty(db)
        if not apply_:
            if write:
                raise SeedError("--write goes with --apply")
            if sheet.exists() and not force:
                raise SeedError(f"{SHEET} exists (you may have edited it); --apply it, or "
                                "--force to start again")
            checks, ok, single = write_sheet(db, sheet)
            typer.echo(f"wrote {SHEET}: {checks} people to CHECK, {ok} to skim; {single} "
                       "others have one spelling")
            return
        p = plan(db, read_sheet(sheet))
    except SeedError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if write:
        files = apply(db, p)
    report(p, paths.root / REPORT, write)
    typer.echo(f"{len(p.persons)} people ({len(p.added)} with one spelling added as is); "
               f"{len(p.changes)} names to correct in "
               f"{len({o.record for o, _ in p.changes})} records; wrote {REPORT}")
    if p.skipped:
        typer.echo(f"{len(p.skipped)} names not written \"Last, Given\" were left out (listed "
                   "in the report)")
    if write:
        typer.echo(f"wrote data/people.yaml and {len(files)} records; run `acad validate`")
    else:
        typer.echo("preview only: add --write to write")


@people_app.command("sort")
def people_sort(root: RootOption = None) -> None:
    """Sort data/people.yaml by surname (accents ignored) and refresh the editor's name
    suggestions (schemas/people-names.schema.json). Commands that change the file do this
    themselves; run it after editing the file by hand."""
    from acad.people import people_path, sort_file

    paths = Paths(root)
    if not people_path(paths).exists():
        typer.echo("data/people.yaml does not exist yet")
        raise typer.Exit(code=1)
    changed = sort_file(paths)
    typer.echo("sorted data/people.yaml" if changed else "data/people.yaml was already sorted")


@app.command()
def audit(
    root: RootOption = None,
    refresh: Annotated[bool, typer.Option(
        "--refresh", help="Ask Crossref again instead of using build/cache/.")] = False,
) -> None:
    """Compare every record that has a DOI with Crossref (author names, title, venue, volume,
    pages, year), and find names spelt two ways across all records. Lists everything in
    build/reports/audit.md for you to check; writes nothing."""
    import sys

    from acad.db import Database
    from acad.enrich.audit import audit as run_audit
    from acad.enrich.audit import report
    from acad.enrich.http import Http

    paths = Paths(root)
    db = Database.load(paths)

    def progress(i: int, n: int, rid: str) -> None:
        if sys.stdout.isatty():
            typer.echo(f"\r[{i}/{n}] {rid:<60}", nl=False)

    try:
        diffs, unknown = run_audit(db, Http(paths.root, refresh=refresh), progress)
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if sys.stdout.isatty():
        typer.echo("\r" + " " * 70 + "\r", nl=False)
    checked = sum(1 for p in db.publications.values() if p.ids.doi)
    from acad.enrich.audit import variants

    spelled = variants(db)
    path = report(diffs, unknown, checked, paths.build / "reports" / "audit.md", spelled)
    by_kind = {k: sum(d.kind == k for d in diffs) for k in dict.fromkeys(d.kind for d in diffs)}
    typer.echo(f"{checked} records, {len(diffs)} differences "
               f"({', '.join(f'{v} {k}' for k, v in by_kind.items()) or 'none'}), "
               f"{len(spelled)} names spelt two ways across records; "
               f"wrote {path.relative_to(paths.root)}")


add_app = typer.Typer(help="Create new records.", no_args_is_help=True)
app.add_typer(add_app, name="add")


@add_app.command("doi")
def add_doi(
    doi: Annotated[str, typer.Argument(help="The DOI, e.g. 10.1016/j.media.2024.103292.")],
    record_id: Annotated[str | None, typer.Option(
        "--id", help="The record ID to use (required with --write; IDs never change).")] = None,
    write: Annotated[bool, typer.Option(
        "--write", help="Write data/publications/<ID>.yaml (default: show it only).")] = False,
    root: RootOption = None,
) -> None:
    """A new journal article, conference paper or preprint from Crossref and NCBI. Shows the
    record and a suggested ID; with --write --id <ID> it writes it. Never edits existing
    records (a new venue is added to venues.yaml)."""
    from acad import yamlio
    from acad.add import AddError, draft, to_node
    from acad.add import write as write_record
    from acad.db import Database
    from acad.enrich.http import Http

    paths = Paths(root)
    db = Database.load(paths)
    try:
        d = draft(db, Http(paths.root), doi)
        rid = record_id or d.suggested_id
        typer.echo(yamlio.dumps(to_node(d.record | {"id": rid})))
        if d.venue_entry:
            typer.echo(f"new venue for venues.yaml: {d.venue_entry}\n")
        for note in d.notes:
            typer.echo(f"  - {note}")
        if not write:
            typer.echo(f"\nsuggested ID: {d.suggested_id} (choose the topic words yourself: IDs "
                       f"never change). To write it:\n  acad add doi {doi} --id {rid} --write")
            return
        if not record_id:
            raise AddError(f"--write needs --id (suggested: {d.suggested_id})")
        path, issues = write_record(db, d, record_id)
    except (AddError, RuntimeError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"\nwrote {path}" + (" and added the venue to data/venues.yaml"
                                    if d.venue_entry else ""))
    for i in issues:
        typer.echo(f"{i.level.upper()} {i.where(paths.root)}: {i.message}")


@app.command("oa-check")
def oa_check(
    ids: Annotated[list[str] | None, typer.Argument(
        help="Record IDs (default: all published journal and conference papers).")] = None,
    root: RootOption = None,
    refresh: Annotated[bool, typer.Option(
        "--refresh", help="Ask OpenAlex again instead of using build/cache/.")] = False,
    new_sheet: Annotated[bool, typer.Option(
        "--new-sheet", help="Overwrite an existing build/reports/oa-review.csv.")] = False,
    apply_sheet: Annotated[Path | None, typer.Option(
        "--apply", help="Write status, embargo and license from this review sheet into the "
        "records.",
        exists=True, dir_okay=False)] = None,
) -> None:
    """Suggest each paper's oa (gold / bronze / green / closed, and the embargo) from OpenAlex
    and the venue policy. Writes build/reports/oa-check.md and a review sheet (oa-review.csv,
    kept if it exists); edit the sheet's status/embargo/license columns, then run with --apply
    to write them."""
    from acad.db import Database
    from acad.enrich.http import Http
    from acad.enrich.oa import apply, check, read_sheet, report, write_sheet

    paths = Paths(root)
    db = Database.load(paths)
    if apply_sheet:
        try:
            written = apply(db, read_sheet(apply_sheet))
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        typer.echo(f"updated oa in {len(written)} records; run `acad validate` to check")
        return
    unknown = [i for i in ids or [] if i not in db.publications]
    if unknown:
        raise typer.BadParameter(f"unknown IDs: {', '.join(unknown)}", param_hint="IDS")
    try:
        rows = check(db, Http(paths.root, refresh=refresh), ids)
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    reports = paths.build / "reports"
    md = report(rows, reports / "oa-check.md")
    sheet = reports / "oa-review.csv"
    if new_sheet or not sheet.exists():
        write_sheet(rows, sheet)
        note = f"wrote {sheet.relative_to(paths.root)}"
    else:
        note = f"kept your {sheet.relative_to(paths.root)} (--new-sheet replaces it)"
    differ = sum(r.differs for r in rows)
    typer.echo(f"{len(rows)} papers, {differ} where the sheet differs from the record; wrote "
               f"{md.relative_to(paths.root)}; {note}")


@app.command()
def schema(root: RootOption = None) -> None:
    """Regenerate schemas/*.json and the VS Code mapping (run after changing the models)."""
    from acad.schemas import write

    paths = Paths(root)
    for path in write(paths):
        typer.echo(f"wrote {path.relative_to(paths.root)}")


if __name__ == "__main__":
    app()
