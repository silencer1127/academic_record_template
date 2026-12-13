# CLAUDE.md

Rules for changing this repository, for people and for Claude sessions. The user guide (every command, option, input and output, and the recipes) is `README.md`.

## What this is

The `acad` tool: it reads an academic record (YAML in a record folder's `data/`) and generates everything else from it: the Harvard Medical School CV (Typst), website JSON, ORCID/Zotero BibTeX, web PDFs, markdown for LLMs, statistics. A record folder lives outside this repository (`acad init` creates one); `src/acad/assets/example/` is the example record. Never hand-edit generated output in a record's `build/`.

## Working agreement

- No global installs (brew, global pip) and no pushes without the owner's say-so; `uv run …` (tests, lint, `acad`) is fine.
- When a command, option, output or rule changes, update `README.md` (Part 1 daily use, Part 2 recipes, Part 3 what to edit, Part 4 command reference, Part 5 inclusion table, Part 6 outputs) in the same change.
- A new data field gets an example in the example record, and `uv run acad validate --root src/acad/assets/example` stays at 0 errors and 0 warnings.
- Every change a user would notice gets a line under an `Unreleased` heading in `CHANGELOG.md`. A release: set the version in `pyproject.toml` and `src/acad/__init__.py`, rename `Unreleased` to `vX.Y.Z (date)`, update the `@vX.Y.Z` in the README's install commands, commit, then tag `vX.Y.Z` (annotated). Pushing the tag is the owner's step.
- Nothing personal in this repository: tests use `tests/fixtures/sample/` (fictional) and the example record; real names, grants, mentees or unpublished work never appear in code, comments, tests or help text. Examples in docstrings use fictional names ("Doe, Jane A.").

## Data rules

- IDs never change once assigned. ID = YAML file name = `files/<ID>/` folder name.
- Papers: `FirstAuthor_TopicKeywords`; preprints add `_Server`; abstracts `FirstAuthor_MeetingYYYY_Keyword`; talks `Talk_YYYY_MM_DD_Host`; theses `Surname_<Degree><Year>`. ASCII only.
- Plain Unicode in YAML, no LaTeX escapes. ISO dates. Past/current is derived from dates, never typed.
- `followed_by` exists only on abstracts, preprints, and conference papers.
- Private fields (grant costs, scores, `notes`) must never reach website output.
- "Me" in author lists is detected from name variants in `data/profile.yaml`.
- Every other person's name is one spelling from `data/people.yaml`: records use the entry's `name`; `fix` holds wrong forms (corrected), `accept` other real names, `not` look-alikes who are someone else. Name problems are warnings, never errors. Mentees link to a person through `person`.
- Numbers quoted in CV text live in `data/facts.yaml` or are computed (`acad.stats.facts`), and are written `{{name}}` in text, never typed inline.

## Files and secrets

- A record's `files/` (PDFs) is not in git. The tool writes into it only `files/<ID>/fulltext.md`.
- A record's `.env` holds the contact email. Never commit it or print its values.

## Code layout

- `src/acad/models/`: the schema (Pydantic). `common.py` (dates, periods, authors), `publication.py`, `talk.py`, `sections.py` (profile + CV sections; `SECTION_FILES` registry).
- `src/acad/db.py`: loads `data/` into a `Database`, collecting `Issue`s with file:line.
- `src/acad/validate.py`: cross-record checks. `src/acad/ids.py`: ID patterns. `src/acad/files.py`: `files/<ID>/` naming and expected PDF variants (missing-files report, including what `webcopy` needs). `src/acad/facts.py`: `{{fact}}` placeholders.
- `src/acad/cite.py`: citation engine (HMS/ICMJE) producing styled runs; `src/acad/writers.py`: runs → plain text, Typst, HTML (escaping). Formatting rules belong in `cite.py` with tests, never in templates.
- `src/acad/outputs/harvard.py`: Harvard CV data (filters, order, dates, mentee counts) → `build/cv/harvard-data.json`. `src/acad/assets/cv/harvard/main.typ` only lays it out (a record's own `cv/harvard/main.typ` replaces it); a record's `cv/harvard/narrative.typ` and `extra/<section>.typ` are hand-written; `cv/harvard/config.yaml` holds the settings; fonts are bundled in `src/acad/assets/fonts/` (`assets.py` finds layout and fonts) and Typst runs with `--ignore-system-fonts`.
- `src/acad/init.py`: `acad init` (empty record or a copy of `assets/example/`).
- `src/acad/enrich/`: outside services. `http.py` (one client: contact email from `.env`, pacing, response cache in `build/cache/http/`), `sources.py` (Crossref, NCBI ID converter), `enrich.py` (`acad enrich`: propose fill/refine/conflict/check/take, round-trip YAML writes), `policy.py` (Open Policy Finder HTML parser, OpenAlex sources, OA default suggestion). Never send the contact email to scraped pages (`anonymous=True`). Tests use `httpx.MockTransport`, never the network.
- `src/acad/titles.py`: sentence case with known terms (`TERMS` + learned from our titles). `src/acad/venues.py` + `models/venue.py`: `data/venues.yaml` (matching by series key, `venues sync`/`fetch`). A venue's `oa_default`/`embargo_default` only pre-fill new papers; never overwrite a paper's `oa` from venue data.
- `src/acad/enrich/audit.py`: `acad audit` (record vs Crossref field by field; spelling variants across records). Read-only.
- `src/acad/add.py`: `acad add doi` (new records only; reuses `enrich.propose` for the fills; never edits existing records).
- `src/acad/enrich/oa.py`: `acad oa-check` (OpenAlex works + venue policy → tier gold/bronze/green/closed + embargo; report and review sheet; `--apply` writes only what the sheet says).
- `src/acad/webcopy.py`: what the website's PDF icon opens (hosted publisher.pdf / author.pdf / pmc.pdf, else the PMC copy online, else no icon) and which files are missing, derived from `oa`, `files/<ID>/` and the date at every build; never stored in YAML. Bronze/closed copies are linked, never re-hosted.
- `src/acad/outputs/webpdfs.py`: `acad build pdfs` → `build/web/pdfs/<ID>.pdf` + `build/web/pdfs.json`. Notice (Typst overlay, page 1 shrunk for the banner) on green `author.pdf`; ghostscript compression by role (lead 300 dpi q90; others 200 dpi q85, 150 dpi q80 over 5 MB); flags identifying download stamps; a bioRxiv/medRxiv/arXiv `author.pdf` has the server's stamp removed and is labelled "Author's version (preprint)". Rebuilds are keyed on the source's SHA-256 + settings (`VERSION`, `PREPRINT_VERSION`). Only web copies are compressed; never compress or alter `files/`.
- `src/acad/outputs/fulltext.py`: `acad build md` → `files/<ID>/fulltext.md` (the only file the tool writes into `files/`), YAML header + docling markdown. Corpus: published/accepted journal articles and conference papers, posted preprints whose follow-up is not out; never abstracts, theses, talks, manuscripts. Preprint stamp stripped first (`strip_preprint_header`); formula second pass only when the fast pass leaves `<!-- formula-not-decoded -->`. Reconversion keyed on the source's SHA-256 + `VERSION`. docling is the optional extra `pdf2md`; tests use a fake converter, never docling.
- `src/acad/outputs/bibtex.py`: one BibTeX entry builder, flavours `orcid` (ASCII, LaTeX escapes, no braces), `zotero` (UTF-8, acronyms brace-protected), `web` (ASCII + braces + PMID/PMCID). Works: published journal articles/conference papers, posted preprints, theses; never abstracts or manuscripts. Key = record ID.
- `src/acad/outputs/web.py`: `acad build web` → `build/web/publications.json`; every field chosen explicitly (private fields must never appear; a test checks); PDF icon from `build/web/pdfs.json`. `sync-web` lists, and with `--write` copies, into the website repo (outside this repo: the owner runs it).
- `src/acad/stats/`: `core.py` (report registry `@report` → `Section`/`Table`/`Chart`, career stages, `my_role`, `mentee_output` shared with the CV, citation units with preprints merged), `reports.py` (one function per statistic), `writers.py` (stats.md, self-contained stats.html), `metrics.py` (`acad metrics`: OpenAlex snapshot → `data/metrics/openalex-<date>.yaml`, never from the HTTP cache), `facts.py` (computed facts; `Database.facts` merges them with facts.yaml). Tests use `httpx.MockTransport`.
- `src/acad/models/person.py` + `src/acad/people.py`: `data/people.yaml` (one entry per person). `people.py` holds matching (`People.match`: exact / accepted / fix / cosmetic / partial / none; `canonical`, `flip` for "First Last" fields), sorting (`sort_key`, `sort_file`), `occurrences` (every name in records, and with `sections=True` mentees, education, training, grant PIs), `rewrite` (writes new spellings keeping layout and quoting; refuses a file it would reformat), raw edits of people.yaml (`edit_people`, `add_persons`, `add_alias`), and the record's `schemas/people-names.schema.json` (editor suggestions; regenerated by people commands). `PersonName` (in `models/common.py`) marks person-name fields so their schema points at that list.
- `src/acad/peopleseed.py`: `acad people seed` (one-time; grouping, best spelling, review sheet, apply). `src/acad/peopleedit.py`: `acad people rename` (`plan_rename`/`apply_rename`, merges) and `acad people check` (`problems`, `run_check` with injectable ask/say). Name checks in `acad validate` are `_names` and `_people_file` in `validate.py`; `add doi`, `enrich --take authors` and `audit` read names through `Database.people`.
- `src/acad/cli.py`: every command; `build all` chains the offline builds (cv, pdfs, web, orcid, zotero, stats, [md], llm) by calling the command functions.
- `src/acad/outputs/llm.py`: `acad build llm` → `build/llm/index.md` (all works, markdown citations, manuscripts included) + `papers/<ID>.md` copied from `fulltext.md`.

## Commands

```bash
uv run pytest
```

```bash
uv run ruff check src tests
```

```bash
uv run acad validate --root src/acad/assets/example
```

```bash
uv run acad init /tmp/record --example
```
