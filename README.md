# Academic Record

One database of your academic record (YAML files in `data/`) and one tool, `acad`, that makes everything else from it: the Harvard Medical School CV, the website's publication data and PDF copies, ORCID and Zotero imports, full-text markdown for LLMs, and statistics.

The CV follows the HMS CV guidelines. For another format, write your own formatter on top of the same database (`src/acad/outputs/harvard.py` is the model to follow).

## Quick start

You need a Mac or Linux machine, a terminal, and about 15 minutes. Your record lives in its own folder, separate from this tool; you never need to clone this repository to use it.

1. **Install the helpers**: [uv](https://docs.astral.sh/uv/) (installs Python and `acad`), [Typst](https://typst.app) (typesets the CV) and Ghostscript (compresses web PDF copies). On a Mac with [Homebrew](https://brew.sh):

   ```bash
   brew install uv typst ghostscript
   ```

   On Linux, install uv with its [installer](https://docs.astral.sh/uv/getting-started/installation/), and Typst and Ghostscript from your package manager.

2. **Install `acad`** (this release, `v0.1.2`):

   ```bash
   uv tool install git+https://github.com/silencer1127/academic_record_template@v0.1.2
   ```

   If uv warns that `~/.local/bin` is not on your `PATH`, run this once, then open a new terminal window:

   ```bash
   uv tool update-shell
   ```

   Check it works:

   ```bash
   acad --help
   ```

3. **Look at the example** (optional). It makes a copy of the example record, builds its CV and opens it; delete the folder afterwards:

   ```bash
   acad init ~/acad-example --example && cd ~/acad-example && acad build cv harvard && open build/cv/harvard.pdf
   ```

   (On Linux, use `xdg-open` instead of `open`.)

4. **Create your own record** somewhere permanent:

   ```bash
   acad init ~/Academic_Record
   ```

   This writes an empty `data/` with a `profile.yaml` to fill in, `cv/harvard/` (CV settings and your narrative), schemas for editor autocomplete, `.gitignore` and `.env.example`.

5. **Fill in your profile and build**, from inside the record folder:

   ```bash
   cd ~/Academic_Record && acad validate && acad build cv harvard
   ```

   Then add your papers (`acad add doi <DOI>`, §2.1) and the CV sections (§3.2), copying the example's files as a starting point.

6. **Keep your record in git, privately.** It will hold private things (grant budgets, review scores, notes, mentees), so use a private repository or none. `acad init` already wrote a `.gitignore` that keeps out `build/`, `files/` (your PDFs) and `.env`:

   ```bash
   cd ~/Academic_Record && git init && git add -A && git commit -m "My academic record"
   ```

7. **For commands that go online** (`acad add doi`, `enrich`, `metrics`, `oa-check`): copy `.env.example` to `.env` in your record folder and put your email in `ACAD_CONTACT_EMAIL`. Crossref, NCBI and OpenAlex ask for a contact address; it is sent only to them.

**Updating.** New versions are listed in [CHANGELOG.md](CHANGELOG.md). To move to a newer release, install it over the old one (your record is not touched):

```bash
uv tool install --force git+https://github.com/silencer1127/academic_record_template@v0.1.2
```

with the new version in place of `v0.1.2`. After an update, run `acad schema` in your record folder to refresh the editor schemas, then `acad validate`.

The example record (`src/acad/assets/example/`) belongs to the author of this tool: the name, ORCID, Google Scholar ID and the published papers and preprints are real and public; everything else (contact details, education, training, appointments, the thesis, grants, mentees, abstracts, talks, manuscripts, committees, honors, teaching, the narrative, and every entry marked `FICTIONAL`) is invented to show how each section works.

Every command runs inside a record folder (or give `--root <folder>`).

**How to use this guide.** Part 1 is the page to keep open: the golden rules and the commands you use most. Part 2 has step-by-step recipes for the things you do now and then (a new paper, a CV update, the website). Parts 3 to 8 are the reference: what to edit where, every command and option, every output file, how the rules work, setup and troubleshooting. Search them when you need a detail.

Companion files: [CHANGELOG.md](CHANGELOG.md) lists the releases; [CLAUDE.md](CLAUDE.md) holds the rules for changing the code (for people and for Claude sessions); [LICENSE](LICENSE) is MIT.

---

## Part 1. Daily use

### 1.1 Golden rules

1. **Edit only `data/`** (and the hand-written CV pieces in `cv/harvard/`). Everything in `build/` is regenerated; never edit it.
2. **IDs never change.** A record's ID is its YAML file name and its `files/<ID>/` folder name (§3.5).
3. **Run `acad validate` after every edit.** It reports problems as `file:line: message`.
4. **PDFs go in `files/<ID>/`** with fixed names (`publisher.pdf`, `author.pdf`, …, §3.6). `files/` is large, so it stays out of git; sync it between machines however you like (Syncthing, Dropbox, …).
5. **Numbers in CV text are never typed.** Use `{{name}}` from `data/facts.yaml` or a computed number (§3.8).
6. **Commit `data/` when you're done** (§2.12), if your record folder is a git repository.
7. **One spelling per person.** Every person's name comes from `data/people.yaml` (§3.10). When `acad validate` warns about a name, run `acad people check`.

### 1.2 The commands you will use most

Every command starts with `uv run` and is run from the repository folder. `acad --help` lists them; `acad <command> --help` shows a command's options.

| Command | What it does | When |
|---|---|---|
| `acad validate` | Checks the whole database | After every edit |
| `acad people check` | Goes through every name warning and lets you choose a fix | When `validate` warns about a name |
| `acad add doi <DOI>` | Shows a new record made from Crossref; add `--id <ID> --write` to save it | A new paper or preprint |
| `acad enrich` | Reports fields Crossref/NCBI can fill; `--write` fills them | After adding papers, or when papers get published |
| `acad build cv harvard` | Builds `build/cv/harvard.pdf` | CV update |
| `acad build all` | Rebuilds every offline output in the right order | After many changes |
| `acad files missing` | Lists PDFs still to collect | When adding PDFs |
| `acad build md` | Converts new or changed paper PDFs to markdown | After adding a paper PDF |
| `acad sync-web --dest <folder>` | Lists what would be copied to the website; add `--write` | Website update |
| `acad metrics` then `acad build stats` | New citation snapshot, then `build/reports/stats.html` | Before a CV update, or any time |

Validate:

```bash
acad validate
```

Build the CV:

```bash
acad build cv harvard
```

Rebuild everything offline (CV, web PDFs, website JSON, ORCID, Zotero, statistics, LLM corpus):

```bash
acad build all
```

### 1.3 Where results land

| You want | Open |
|---|---|
| The CV | `build/cv/harvard.pdf` |
| Statistics | `build/reports/stats.html` (in a browser) |
| Files for the website | `build/web/publications.json` and `build/web/pdfs/` |
| ORCID / Zotero imports | `build/orcid/works.bib`, `build/zotero/works.bib` |
| LLM corpus for grant writing | `build/llm/` (`index.md` + `papers/`) |
| What to fix or collect | `build/reports/*.md` (§6.2) |

---

## Part 2. Recipes

Each recipe lists the steps in order. Commands that go online are marked 🌐; they send only DOIs, your ORCID and the contact email from `.env` to Crossref, NCBI and OpenAlex (§7.5).

### 2.1 A new paper or preprint with a DOI

1. 🌐 Preview the record and the suggested ID:

   ```bash
   acad add doi 10.1016/j.media.2024.103292
   ```

2. Choose the ID yourself (pattern in §3.5; the topic words are your choice, since the ID never changes), then write it:

   ```bash
   acad add doi 10.1016/j.media.2024.103292 --id Li_JOSA --write
   ```

   This writes `data/publications/<ID>.yaml`. If the journal or conference is new, it also adds it to `data/venues.yaml`. It never edits existing records and refuses a DOI or ID that is already used. arXiv and Zenodo DOIs are not in Crossref: add those records by hand (§2.3).
3. Read the notes it printed, then edit the new YAML by hand where needed:
   - names: it already wrote every co-author it knows the way `data/people.yaml` spells them (and said so); new people and likely matches are listed for step 5;
   - `equal: first` / `equal: senior` on co-first / co-senior authors (2 or more, at the start or the end of the list);
   - `mentee: true` on mentee authors (it flags the ones it recognizes);
   - `genre:` if not research (`review`, `editorial`, `letter`, `case_report`, …);
   - `oa:` if you paid for open access (`{status: gold, license: cc-by}`); otherwise it starts from the venue's default;
   - for a conference paper, the `event` (city, region, country, `start`/`end`);
   - links: `links: {code: …, video: …}`.
4. If this paper follows a preprint, abstract or conference paper already in the database, add `followed_by: [<new ID>]` **to that earlier record** (not to the new one).
5. Check, and settle any name warnings (new co-authors, spellings it couldn't place; §2.13):

   ```bash
   acad validate
   ```

   ```bash
   acad people check
   ```

6. Save the PDF as `files/<ID>/publisher.pdf` (for a preprint: `files/<ID>/author.pdf`). For a green paper, also keep your accepted manuscript as `files/<ID>/author.pdf`. Download the publisher copy while logged out, so it carries no "Downloaded by Harvard" stamp.
7. If the venue was new: find it on <https://openpolicyfinder.jisc.ac.uk>, paste its page address as `policy_url:` in its `data/venues.yaml` entry, then 🌐 `acad venues fetch "<Venue name>"`. Conferences usually have no policy page: set `model`, `oa_default` and `embargo_default` by hand.
8. Optional: 🌐 `acad oa-check <ID>` compares your `oa` with OpenAlex (Part 4, `oa-check`).
9. Rebuild: the full text (`acad build md <ID>`), then everything else (`acad build all`), then the website (§2.5), ORCID/Zotero (§2.6).

### 2.2 A paper moves along (submitted → accepted → published)

1. In `data/publications/<ID>.yaml`, change `status` (lifecycle in §3.4) and add the date you know (`date: {accepted: 2026-12-03}`, later `online:` and `published:`).
2. When it is published and has a DOI, add `ids: {doi: …}`, then 🌐 fill the rest from Crossref and NCBI:

   ```bash
   acad enrich <ID>
   ```

   ```bash
   acad enrich <ID> --write
   ```

   The first prints a report (`build/reports/enrich.md`); `--write` fills empty fields only (volume, pages, dates, PMID, PMCID…). If Crossref's title or author list is better than yours, adopt it with `--take title` or `--take authors` (needs the ID).
3. Set `oa` (§7.1) if it isn't set, and save the PDF as in §2.1 step 6. If the journal is new, follow §2.1 step 7 (🌐 `acad venues sync` adds it to `venues.yaml`).
4. Nothing else changes by hand: the preprint or abstract it follows drops out of the CV's preprint/abstract lists by itself once the paper is accepted, in press or published, and the full-text corpus swaps the preprint for the paper at the next `acad build md`.
5. `acad validate`, then rebuild (§2.9).

### 2.3 A manuscript, abstract or talk without a DOI

No command creates these; copy a similar file and edit it. VS Code with the YAML extension autocompletes every field (§8.3).

- **Manuscript:** copy any file in `data/publications/` with `status: submitted`, e.g. `Novak_TractMapping.yaml` in the example record. Name it `FirstAuthor_TopicKeywords.yaml`, set `id:` to the same name, `type: journal_article` (or `conference_paper`), `status: in_preparation` / `submitted`, `title`, `authors` (with `mentee: true`, `equal: …`), and `date: {submitted: 2026-11}`.
- **Abstract:** copy e.g. `Rivera_EXS2025_NetworkVariability.yaml`. ID `FirstAuthor_MeetingYYYY_Keyword`. Fill `event` (name, abbrev, city, region, country, `start`, `end`), `date: {published: …}`, `presentation: poster` or `oral`, `presenter`, and later `followed_by: [<paper ID>]`. Files: `abstract.pdf` (as submitted), `poster.pdf`, optionally `publisher.pdf` (as printed) and `slides.pdf`.
- **Preprint without a Crossref DOI (arXiv):** copy e.g. `Li_JParc_arXiv.yaml`: `type: preprint`, `status: posted`, `server: {name: arXiv}`, `ids: {arxiv: …}`.
- **Talk:** copy a file in `data/talks/`. ID `Talk_YYYY_MM_DD_Host`, exact `date`, `kind`, `scope` (local / regional / national / international), host, institution, location, `status: scheduled` (change to `delivered` afterwards). For a selected oral, set `kind: selected_oral` and `based_on: [<abstract ID>]`.

Then `acad validate`.

### 2.4 Updating the CV

1. Bring up to date what goes stale: grants (status, dates, `review` and `status_as_of` of submitted ones), mentees (current positions), talks (`scheduled` → `delivered`), appointments, honors, the numbers in `data/facts.yaml` (with their `as_of`), and the narrative.
2. 🌐 Optional but recommended: a fresh citation snapshot, so computed numbers like `{{h_index}}` are current:

   ```bash
   acad metrics
   ```

3. 🌐 Fill new metadata: `acad enrich`, read `build/reports/enrich.md`, then `acad enrich --write`.
4. `acad validate` until it shows 0 errors (warnings are worth reading).
5. Build and read the PDF:

   ```bash
   acad build cv harvard
   ```

   `--date 2026-12-01` sets the "Date Prepared" line, if it shouldn't be today.
6. Settings (sections shown, abstract window, journal names) are in `cv/harvard/config.yaml`; the narrative is `cv/harvard/narrative.typ` (§3.9).

### 2.5 Updating the website

1. Rebuild the PDF copies (only new or changed papers are processed):

   ```bash
   acad build pdfs
   ```

   Read the terminal lines and `build/reports/web-pdfs.md`: `STAMP` = a publisher PDF carries an identifying download stamp (replace it); `PREPRINT` = a green paper's `author.pdf` is really the preprint (replace it if you find the accepted manuscript); embargoes ending in the next 90 days.
2. Rebuild the publication data:

   ```bash
   acad build web
   ```

3. See what would change in the website repository (nothing is written):

   ```bash
   acad sync-web --dest ../website/data
   ```

   `--dest` is the folder that should receive `publications.json` (the website's templates that read it are yours to write); PDFs go to `<dest>/pdfs` unless you give `--pdf-dir`. PDFs in that folder that are no longer hosted are listed for removal.
4. If the list is right, apply it, then commit and deploy the website as usual:

   ```bash
   acad sync-web --dest ../website/data --write
   ```

Rebuild the website after an embargo ends, too: copies appear by themselves at the next build (`acad build pdfs` lists embargoes ending soon).

### 2.6 Updating ORCID and Zotero

1. Export only works that appeared since your last import (keep a note of that date):

   ```bash
   acad build orcid --since 2026-11-21
   ```

   ```bash
   acad build zotero --since 2026-11-21
   ```

   Without `--since`, all works are exported (published journal articles and conference papers, posted preprints, theses; never abstracts or manuscripts).
2. ORCID: *Works → Add → Import BibTeX*, choose `build/orcid/works.bib`. SciENcv then pulls from ORCID.
3. Zotero: *File → Import…*, choose `build/zotero/works.bib`.

### 2.7 Grant writing with an LLM

1. After adding or replacing paper PDFs, convert the new ones (only new or changed PDFs; a stopped run resumes):

   ```bash
   acad build md
   ```

   `acad build md --list` shows what would be converted. Papers with equations get a slow second pass (about 30 s per equation, once). Needs the converter: `uv sync --extra pdf2md` (§8.1).
2. Assemble the corpus:

   ```bash
   acad build llm
   ```

3. Give the LLM tool the folder `build/llm/`: `index.md` lists every work with its citation (manuscripts included, marked with their status), and `papers/<ID>.md` holds the full text of each published paper and unpublished preprint. Each full text starts with a header (title, authors, venue, date, DOI).

### 2.8 Citations and statistics

```bash
acad metrics
```

```bash
acad build stats
```

The first 🌐 saves `data/metrics/openalex-<today>.yaml` (commit it: each snapshot adds to the history). The second writes `build/reports/stats.html` (open it in a browser; click a column heading to sort) and `stats.md`: authorship by career stage, mentee output, citations with h-index and the change since the previous snapshot, and the computed numbers you can quote in CV text.

### 2.9 After many changes: rebuild everything, in order

```bash
acad build all
```

It runs, in this order: Harvard CV (stops at validation errors) → web PDFs → website JSON → ORCID → Zotero → statistics → LLM corpus. `--md` adds the markdown conversion before the LLM corpus. It never goes online, so the full sequence is:

| Step | Command | Why this order |
|---|---|---|
| 1 | edit `data/`, add PDFs to `files/` | the source |
| 2 | 🌐 `acad enrich` (then `--write`) | fills metadata the outputs use |
| 3 | 🌐 `acad venues sync`, `acad venues fetch` (if new venues) | venue data feeds OA defaults and notices |
| 4 | `acad validate` | everything below assumes valid data |
| 5 | 🌐 `acad metrics` (optional) | statistics and computed numbers read the latest snapshot |
| 6 | `acad build md` (if paper PDFs changed) | the LLM corpus copies its output |
| 7 | `acad build all` | CV, PDFs, website JSON, BibTeX, stats, LLM corpus |
| 8 | `acad sync-web --dest … --write` | publishes what step 7 built |
| 9 | commit `data/` (§2.12) | |

Dependencies between outputs: the website JSON reads `build/web/pdfs.json` (from `build pdfs`) for the PDF icons; `build llm` reads `files/<ID>/fulltext.md` (from `build md`); `build stats` and every computed CV number like `{{h_index}}` read the latest `data/metrics/` snapshot. Everything else reads only `data/`.

### 2.10 Once a year

- 🌐 `acad venues fetch --refresh`: re-reads every venue's open-access policy; `build/reports/venues.md` lists what changed (e.g. a journal turning fully OA). Existing papers are never changed; decide yourself whether a paper's `oa` should follow.
- 🌐 `acad audit`: compares every record with Crossref. A name spelt on purpose as `people.yaml` has it is not a difference. Report only (`build/reports/audit.md`).
- Go through the list in §2.4, step 1, for every section.

### 2.11 Renaming a manuscript

IDs never change once a paper is accepted. A manuscript whose first author or topic changes before acceptance may be renamed by hand (there is no command for records; `acad people rename` renames people, §2.13):

1. Rename `data/publications/<old>.yaml` to `<new>.yaml` and change its `id:`.
2. Rename the folder `files/<old>/` to `files/<new>/`.
3. Replace `<old>` everywhere it is referenced: `followed_by` in other records, `based_on` in talks. Search `data/` for the old ID.
4. `acad validate`.

### 2.12 Saving your work

If your record folder is a git repository (`git init` once; `acad init` already wrote a `.gitignore`), `data/` and `cv/` are in it; `files/` and `build/` are not. After a session of edits:

```bash
git status
```

```bash
git add data cv && git commit -m "Update record" && git push
```

Keep a private repository for your record: it holds unpublished work, grant costs and notes. PDFs in `files/` travel some other way. `.env` (your contact email) is never committed.

### 2.13 People's names

Every person has one spelling, kept in `data/people.yaml` (§3.10). The tool uses it everywhere: `acad add doi` writes known co-authors that way, `acad validate` warns about any other spelling, and the CV, website, ORCID and Zotero all print it.

**A name warning (new co-author, short form, missing accent).** Run:

```bash
acad people check
```

It first offers to correct, all at once, the names `people.yaml` already knows how to write (a spelling under `fix`, or one that differs only in accents, case or punctuation). Then it shows each other name with the people it may be, and you choose:

| Choice | Effect |
|---|---|
| `1`, `2`, … | Write that person's spelling in these records. It then asks whether to remember the old spelling under `fix` (yes for a short form or missing accents, so it's corrected automatically next time; no for a typo) |
| `r1`, `r2`, … | This name becomes that person's spelling everywhere (as `people rename`) |
| `a` | A new person, added to `people.yaml` (marked `not` the people it resembled) |
| `e` | Type the right spelling |
| `s` / `q` | Skip this one / stop |

Each choice is written at once; `git restore data/` undoes the session before you commit. A grant PI surname nobody has asks for the person's full name.

**A person's spelling should change** (a middle name you learned, an accent, a name change):

```bash
acad people rename "Doe, Jane" "Doe, Jane A."
```

```bash
acad people rename "Doe, Jane" "Doe, Jane A." --write
```

The first shows every place that changes; `--write` writes `people.yaml` and every record and section file that writes the person (bylines, presenters, thesis committees, `mentees.yaml`, education advisors and training mentors as "First Last", grant PI surnames). The old spelling goes under `fix`; add `--no-fix` if it was a typo. Renaming to another person's name merges the two entries.

**Two people with similar names** (`acad validate` says two entries "look like the same person"): if they are one person, merge them with `acad people rename`; if they are two, add `not:` to one of them:

```yaml
- name: Zhang, Wei
  not:
  - Zhang, Wei L.
```

**Looking someone up:** `acad people show rivera` lists the entry, every spelling found in records with how many records use it, and spellings nobody owns yet (accents and case ignored). A full name (`"Doe, Jane"`) also says how it matches.

**Editing `people.yaml` by hand** is fine; then run `acad people sort` (keeps it sorted by surname and refreshes the editor's name suggestions) and `acad validate`.

---

## Part 3. What to edit, and where

### 3.1 Folders

| Folder | Contents | In git? |
|---|---|---|
| `data/` | The database (YAML) | Yes |
| `data/publications/<ID>.yaml` | One file per paper, preprint, abstract, manuscript, thesis | Yes |
| `data/talks/<ID>.yaml` | One file per talk | Yes |
| `data/metrics/` | Citation snapshots (`acad metrics`); generated, never edited | Yes |
| `files/<ID>/` | PDFs per record, plus generated `fulltext.md` | No (too large) |
| `cv/harvard/` | Settings (`config.yaml`), narrative and extra sections (yours); optionally your own `main.typ` to replace the bundled layout | Yes |
| `cv/fonts/` | Optional: your own fonts (the tool bundles TeX Gyre, so the PDF is identical on every machine) | Yes |
| `build/` | Everything generated; safe to delete | No |
| `schemas/` and `.vscode/` | JSON Schemas for editor autocomplete (`acad schema`; written by `acad init`) | Your choice |

The tool itself (`src/acad/`, with the data schema in `models/`, the CV layout and fonts in `assets/`) lives in its own repository, not in your record folder.

### 3.2 Data files

| File | Holds | Shape |
|---|---|---|
| `profile.yaml` | Name, display name, `name_variants` (how your name appears in author lists: this is how "me" is found), addresses, phone, email, homepage, ORCID, Scholar | one mapping |
| `publications/<ID>.yaml` | Papers, preprints, abstracts, manuscripts, theses (§3.3) | one record per file |
| `talks/<ID>.yaml` | Talks (§3.7) | one record per file |
| `education.yaml` | Degrees: `end` (conferred), `degree`, `field`, `advisors`, `institution`, `location` | list |
| `training.yaml` | Postdoctoral training: `start`/`end`, `title`, `department`, `mentors`, `institution` | list |
| `appointments.yaml` | `kind`: `faculty`, `hospital`, `harvard_program`, `other_professional`, `leadership` (needs `scope`); `title`, `department`, `institution`, `effort`, … | list |
| `committees.yaml` | `scope`, `name`, `institution`, `roles` (each with dates) | list |
| `societies.yaml` | `name`, `abbrev`, membership dates, `roles` | list |
| `grant_reviews.yaml` | `organization`, `committee`, `membership` (`ad_hoc`/`permanent`), `roles` | list |
| `editorial.yaml` | `reviewer` (journals), `conference_reviewer`, `roles` | one mapping |
| `honors.yaml` | `date`, `name`, `organization`, `achievement` | list |
| `funding.yaml` | Grants: `kind`, `status` (`funded`/`submitted`/`not_funded`/`withdrawn`), `title`, `agency`, `mechanism`, `number`, `role`, `pi`, dates, `nce_end`; private: `direct_costs`, `review`, `status_note`, `status_as_of` | list |
| `teaching.yaml` | `kind` (`course`, `trainee_teaching`, `clinical_supervision`, `research_supervision`, `peer_teaching`), `title`, `institution`, `audience`, `effort` | list |
| `mentees.yaml` | `id` (fixed label, e.g. `Novak_Mark`), `person` (who they are in `people.yaml`, "Last, Given": links papers to the mentee), `name` (only when the CV should show something other than `person` as "First Last", e.g. a nickname), `category`, dates, `current_position`, `mentoring_role`, `meetings`, `accomplishments` (free text only; publication counts are computed) | list |
| `people.yaml` | One entry per person named anywhere (§3.10): `name` (the one spelling), `fix`, `accept`, `not`, `notes` (private). Kept sorted by surname | list |
| `innovations.yaml` | `kind` (clinical/teaching/technological), `title`, `description` (may use `{{fact}}`), `links`, `patents` | list |
| `community.yaml`, `clinical.yaml` | HMS sections not used yet (ready when needed) | list / mapping |
| `facts.yaml` | Numbers quoted in CV text (§3.8) | mapping |
| `venues.yaml` | Journals and conference series with their open-access policy (§7.1); made by `acad venues sync/fetch` and `add doi` | list |

Everywhere: dates are ISO and may be partial (`2021`, `2021-02`, `2021-02-15`); talks need exact dates. Leave `end` out for something ongoing: "current" vs "past" is worked out from the dates. Entries with breaks use `periods: [{start, end}, …]` instead of `start`/`end`. `notes:` is allowed on publications, talks and venues and is private (never exported). Fields marked private in the schema (grant costs, scores) never reach the website.

### 3.3 A publication record

```yaml
id: Rivera_NetworkVariability        # = file name = files/ folder
type: journal_article                # §3.4
genre: research                      # research | review | editorial | letter | case_report | guideline | educational | consortium | other
status: published                    # §3.4
title: Individual variability of functional networks   # sentence case, plain Unicode
authors:
  - name: Rivera, Sofia M.           # "Last, Given"; no quotes needed in this form
    mentee: true
  - name: Chen, Amy L.
    equal: senior                    # equal: first | senior
  - name: Li, Jian
    equal: senior
journal: {name: Journal of Example Neuroscience, abbrev: J Example Neurosci}
volume: "12"
issue: "3"
article_number: e70352               # or pages: "786-790"
date: {published: 2025-10, online: 2025-09-20}       # also accepted:, submitted:
ids: {doi: 10.5555/example.2025.0001, pmid: "…", pmcid: PMC…, openalex: W…}
links: {url: …, code: …, video: …, slides: …, data: …}
oa: {status: gold, license: cc-by, checked: 2026-11-21}   # or {status: green, embargo: 12}
followed_by: [Some_Paper]            # only on abstracts, preprints, conference papers
awards: []
keywords: []
abstract: …
commentaries:                        # works by others about this one
  - {kind: "News & Views", authors: [...], title: …, journal: {name: …}, date: {published: …}, ids: {doi: …}}
notes: private, never exported
```

Other fields by type:

- **Conference paper / abstract:** `event: {name, abbrev, city, region, country, start, end}`, `proceedings: {name}`, `publisher`, `abstract_number`.
- **Abstract only:** `presentation: poster | oral`, `presenter: "Last, Given"`.
- **Preprint:** `server: {name: bioRxiv}`, `ids: {doi: …, arxiv: …}`.
- **Thesis:** `thesis: {degree, school, location, program, advisors, committee, pages}`.
- **Optional:** `peer_reviewed: true/false` overrides the default (journal articles and conference papers are peer-reviewed except letters, case reports and editorials).

**`mentee: true`** marks an author as your mentee on that work. The name must be a mentee's `person` in `mentees.yaml`, or a spelling `people.yaml` corrects to it (the validator checks it, and warns when a mentee co-author on a record from the mentorship period isn't flagged; write `mentee: false` to say that's on purpose). Mentee counts in the CV and the statistics are computed from these flags.

**`followed_by`** links an earlier work (abstract, preprint, conference paper) to the full paper on the same topic, by ID, or `external` if that paper isn't in the database. It counts only once a target is accepted, in press or published; until then the earlier work is treated as standalone. Effects: the CV stops listing a followed abstract or preprint; the markdown corpus drops a followed preprint; statistics add a preprint's citations to its paper.

### 3.4 Types and statuses

| Type | Allowed statuses |
|---|---|
| `journal_article`, `conference_paper` | `in_preparation` → `submitted` → `revision` → `accepted` → `in_press` → `published`; `on_hold` (shelved, excluded from every public output) |
| `preprint` | `submitted` → `posted` |
| `abstract` | `submitted` → `accepted` → `published` |
| `thesis` | `in_preparation`, `published` |
| `book`, `chapter`, `other` | `in_preparation`, `on_hold`, `submitted`, `accepted`, `in_press`, `published` |

"Manuscripts" means `in_preparation`, `on_hold`, `submitted` and `revision`: they never appear in public outputs.

### 3.5 IDs

| Kind | Pattern | Example |
|---|---|---|
| Paper, letter, case report, manuscript | `FirstAuthor_TopicKeywords` | `Li_SubcorticalDMN` |
| Preprint | `FirstAuthor_TopicKeywords_Server` | `Li_JParc_arXiv` |
| Abstract | `FirstAuthor_MeetingYYYY_Keyword` | `Rivera_EXS2025_NetworkVariability` |
| Talk | `Talk_YYYY_MM_DD_Host` | `Talk_2025_10_15_ExampleU` |
| Thesis | `Surname_<Degree><Year>` | `Li_PhD2019` |

ASCII only (no accents), 1–3 CamelCase topic words, multi-word surnames joined (`VanDyke`). No year or venue in paper IDs: they can change before publication.

### 3.6 Files in `files/<ID>/`

| File | What | Who |
|---|---|---|
| `publisher.pdf` | The published version (download while logged out); for an abstract, the printed version | You |
| `author.pdf` | Your accepted manuscript (green papers), or the preprint's PDF | You |
| `pmc.pdf` | The PMC copy | You |
| `supp.pdf`, `supp-2.pdf`, … | Supplementary material | You |
| `abstract.pdf` | An abstract as submitted | You |
| `poster.pdf`, `slides.pdf` | Poster, slides | You |
| `fulltext.md` | Full text for LLMs | `acad build md` |

Other names are flagged by `acad validate`. `acad files missing` tells you which files each record should have (Part 4).

### 3.7 A talk record

```yaml
id: Talk_2025_10_15_ExampleU
date: 2025-10-15                     # exact date required
title: Fictional advances in functional brain mapping
kind: invited_talk                   # invited_talk | seminar | selected_oral | keynote | plenary | grand_rounds | lecture | workshop | panel | moderator | visiting_professorship | other
event: …                             # meeting name; event_abbrev: …
series: …                            # e.g. a seminar series
host: Department of Example Studies
institution: Example University
location: {city: Springfield, region: MA, country: USA}
scope: local                         # local | regional | national | international (HMS definitions)
invited: true
format: in_person                    # in_person | virtual | hybrid
status: delivered                    # scheduled | delivered | cancelled | postponed
recognition: …                       # e.g. "Finalist, best paper award"
based_on: [Some_Abstract_ID]         # for a selected oral
links: {video: …, slides: …}
```

### 3.8 Numbers in CV text

Never type a number into CV text. Two kinds are available everywhere:

- **Kept by you** in `data/facts.yaml`, e.g. software downloads:

  ```yaml
  exampletool_downloads: {value: 1200, as_of: 2026-11, about: Downloads of ExampleTool, source: …}
  ```

  Update `value` and `as_of` together.
- **Computed** from the record at every build: `papers_total`, `papers_journal`, `papers_conference`, `papers_first_author`, `papers_senior_author`, `papers_lead_author`, `preprints_unpublished`, `abstracts_total`, `manuscripts_under_review`, `mentees_total`, `mentees_current`, `mentee_papers`, and from the latest citation snapshot `citations_total`, `h_index`, `i10_index`. Current values are listed in `build/reports/stats.html`. A name can't be both computed and in `facts.yaml`.

How to write them:

| Where | Value | Its date |
|---|---|---|
| YAML text fields (e.g. `innovations.yaml`) | `{{exampletool_downloads}}` | `{{exampletool_downloads.as_of}}` (MM/YYYY) |
| `cv/harvard/narrative.typ`, `extra/*.typ` | `#facts.exampletool_downloads.value` | `#facts.exampletool_downloads.as_of` |

`narrative.typ` also has `#numbers.journal`, `#numbers.conference`, `#numbers.first_author`, `#numbers.co_first_author`, `#numbers.abstracts`, `#numbers.preprints` (counted as the CV lists them). `acad validate` reports any placeholder that names no number.

### 3.9 The CV's hand-written parts

- `cv/harvard/config.yaml`: which sections show (`true`/`false`; a section without data is hidden anyway), `abstract_window_years` (abstracts from the last N years; default 3; award-winning abstracts always listed), `preprint_window_years` (default `null` = all preprints not followed by a paper), `journal_names` (`full` or `abbrev`).
- `cv/harvard/narrative.typ`: the narrative report, in Typst markup (`*bold*`, `_italic_`, `#underline[…]`).
- `cv/harvard/extra/<section>.typ`: optional hand-written content added under a section, where `<section>` is a key from `config.yaml` (e.g. `extra/community.typ`).
- `cv/harvard/main.typ`: the layout only; normally never edited.

What the CV lists: journal articles and conference papers that are accepted, in press or published; letters and case reports in their own sections; abstracts from the window, not followed by a paper and not presented as a selected oral (award winners always); preprints not followed by a paper; theses; talks; and all the HMS sections from the other data files. Manuscripts are never listed. Your name is bold; `*` marks co-first/co-senior authors, `**` a mentee first author.

### 3.10 People's names (`people.yaml`)

```yaml
- name: Doe, Jane A.        # the one spelling every record uses: "Last, Given Middle", with accents
  fix:                         # spellings seen in records that are corrected to `name`
  - Doe, Jane
- name: Doe, Jane
  accept:                      # other real names of this person (e.g. before marriage), left as written
  - Roe, Jane
- name: Zhang, Wei
  not:                         # similar names that are someone else: never asked about again
  - Zhang, Wei L.
```

One name per line as above. In the `[ ]` form each name needs quotes, because the comma would split it: `fix: ["Doe, Jane"]`.

How a name in a record is judged:

| The name… | Result |
|---|---|
| is someone's `name`, or in their `accept` | fine |
| is in someone's `fix` | warning; `people check` corrects it |
| differs from one person only in accents, case, spaces or punctuation (`Muller, Jurgen`) | warning; corrected automatically by `add doi`, `enrich --take authors` and `people check` |
| may be someone (missing or shortened middle name, initial, short form such as Dan/Daniel or Nick/Nicholas, near spelling, one half of a double surname) | warning listing who it may be; you choose in `people check` |
| is like nobody | warning; `people check` adds the person |

Where names are checked: authors, editors, commentary authors, presenters, thesis advisors and committees, mentees' `person`; education `advisors` and training `mentors` are written "First Last" and compared that way; grant `pi` holds surnames, which must belong to someone in the file. `acad validate` also checks the file itself: a spelling under two people is an error; two entries that look like one person are a warning (merge them, or add `not`). Name problems are always warnings, never errors: they never stop a build.

Your own name is found through `name_variants` in `profile.yaml`, not through this file.

---

## Part 4. Command reference

All commands accept `--root <folder>` (use another record folder) and `--help`. "Writes" lists every file a command creates or changes. 🌐 = goes online.

### Checking

**`acad validate [--strict]`**
Checks schema, IDs (file and folder names), authors and mentee flags, people's names against `people.yaml` and the file itself (§3.10), `followed_by` targets, talks, identifiers, titles (non-ASCII characters), dates, mentorship periods, `{{fact}}` placeholders, venues, `oa` (embargo where needed), and the `files/` layout (unknown file names, folders without a record, `author.pdf` in an abstract folder).
- `--strict`: exit with an error on warnings too.
- Reads `data/`, `files/`, `cv/`. Writes nothing.

**`acad files missing [--variant V] [--type T]`**
Which PDFs each record should have and doesn't: `publisher.pdf` for published papers (plus what the website's PDF icon needs: `author.pdf` as a warning and `pmc.pdf` for green papers after the embargo), `author.pdf` for posted preprints and theses, `abstract.pdf` (and `poster.pdf` for posters) for abstracts. Talks and manuscripts need none.
- `--variant`: only one file kind (`publisher`, `author`, `pmc`, `abstract`, `poster`, `slides`, `supp`). `--type`: only one record type (`journal_article`, `abstract`, …).
- Writes `build/reports/missing-files.md` and `.csv` (with download links).

**`acad audit [--refresh]`** 🌐
Compares every record that has a DOI with Crossref (author names, title, venue, volume, pages, year) and lists author names spelt two ways across records. Names are compared as `people.yaml` spells them, so a deliberate correction (`Taylor, Kenneth N.` where Crossref prints `Ken`) is not a difference.
- `--refresh`: ask Crossref again instead of using the cache.
- Writes only `build/reports/audit.md`; never changes data.

**`acad info`**
Shows the tool version and where the folders are.

### Adding and filling data

**`acad add doi <DOI> [--id ID] [--write]`** 🌐
A new journal article, conference paper or preprint from Crossref and NCBI: sentence-case title (acronyms kept), authors (written as `people.yaml` spells known people; new people and likely matches listed in the notes; mentees flagged), journal with NLM abbreviation, dates, volume/pages, PMID/PMCID, abstract, `oa` pre-filled from the venue's default. Prints the record, notes on what to check, and a suggested ID.
- Without `--write`: shows only. `--id`: the ID to use (required with `--write`). `--write`: writes `data/publications/<ID>.yaml` and, for a new venue, an entry in `data/venues.yaml`.
- Never edits an existing record; refuses a DOI or ID already in the database.

**`acad enrich [IDS…] [--write] [--refresh] [--take title|authors]`** 🌐
For journal articles, conference papers and preprints with a DOI (all, or the given IDs): what Crossref and NCBI can add. Kinds of change: *fill* (an empty field), *refine* (a more exact date in the same year), *conflict* (a different value: reported only), *check* (worth a look).
- Without `--write`: report only. `--write`: writes fills and refinements into the YAML (comments and order preserved). `--take title` / `--take authors` (repeatable, needs IDs): adopt Crossref's title or author list (authors already in the record keep their spelling; new ones are written as `people.yaml` spells them). `--refresh`: ignore the cache.
- Writes `build/reports/enrich.md`; with `--write`, `data/publications/*.yaml`.

**`acad oa-check [IDS…] [--refresh] [--new-sheet] [--apply SHEET]`** 🌐
Suggests each published paper's open-access tier and embargo from OpenAlex and the venue policy (rules in §7.1). Default: all published journal articles and conference papers.
- Writes `build/reports/oa-check.md` and the review sheet `build/reports/oa-review.csv`. An existing sheet is kept (your edits survive); `--new-sheet` replaces it.
- Edit the sheet's `status`, `embargo`, `license` columns, then `--apply build/reports/oa-review.csv` writes exactly those (plus `oa.checked` and `ids.openalex`) into the records. The sheet is checked first: unknown tiers, green/bronze without an embargo, or an embargo on gold/closed are refused.
- `--refresh`: ask OpenAlex again.

**`acad venues sync`** 🌐
Adds every journal and conference series used in the records but missing from `data/venues.yaml` (with ISSNs from Crossref). Writes `data/venues.yaml`.

**`acad venues fetch [NAMES…] [--refresh]`** 🌐
For venues with a `policy_url` (an Open Policy Finder page, which you add by hand), reads the policy and fills `publisher`, `issn`, `model` (subscription/hybrid/gold/diamond), `oa_default`, `embargo_default` where empty; a different suggestion is reported, never written. Reports which policies changed since the last check.
- `NAMES`: only these venues. `--refresh`: re-read the pages (do this yearly).
- Writes `data/venues.yaml` and `build/reports/venues.md`. Papers are never changed.

**`acad metrics`** 🌐
A citation snapshot from OpenAlex: each public work's citation count and counts by year (works found by DOI, 40 per request), plus OpenAlex's author profile found by your ORCID. Never uses the cache.
- Writes `data/metrics/openalex-<today>.yaml` (same day = overwritten). Commit it.

### People's names

**`acad people check`**
Goes through every name `acad validate` warns about (§2.13): first the names `people.yaml` can correct by itself, all at once; then each other name with the people it may be, to correct, add, rename (`r1`), type, or skip. Each choice is written at once.
- Writes `data/people.yaml`, and the records and section files whose names change.

**`acad people rename OLD NEW [--write] [--no-fix]`**
Changes a person's spelling in `people.yaml` and wherever it is written: records, `mentees.yaml`, education and training ("First Last"), grant PI surnames (only when nobody else has that surname). `NEW` being another person's name merges the two.
- Without `--write`: lists the changes. `--no-fix`: don't keep the old spelling under `fix`. Refuses a `NEW` that is a known spelling of someone else.
- Layout and quoting of every file are kept; a file the tool would reformat is refused.

**`acad people show QUERY [--records]`**
People whose name contains `QUERY` (accents and case ignored): their entry, each spelling in the records with its number of records, and matching spellings nobody owns. A full `"Last, Given"` also says how it matches.
- `--records`: list the records of correct spellings too. Writes nothing.

**`acad people sort`**
Sorts `people.yaml` by surname (accents ignored; comments stay with their entries) and refreshes the editor's name suggestions. The other `people` commands do this themselves.
- Writes `data/people.yaml`, `schemas/people-names.schema.json`.

**`acad people seed [--apply] [--write] [--force]`**
One-time setup (done 2026-12): drafts `people.yaml` from the names in the records. Without options: writes the review sheet `build/people/seed.yaml` (people spelled more than one way, the unclear ones marked CHECK). `--apply`: checks the edited sheet and lists every correction (`build/reports/people-seed.md`); `--apply --write`: writes `people.yaml` and corrects the records. Refuses once `people.yaml` has entries; `--force` overwrites an existing sheet.

### Building outputs

**`acad build cv harvard [--date YYYY-MM-DD] [--data-only]`**
Validates first (stops at errors), writes the CV data, then compiles it with Typst using the bundled fonts.
- `--date`: the "Date Prepared" date (default today; also the reference for the abstract window). `--data-only`: write the JSON, skip Typst.
- Reads `data/`, `data/metrics/` (computed numbers), `cv/harvard/`. Writes `build/cv/harvard-data.json`, `build/cv/harvard.pdf`. Needs `typst`.

**`acad build pdfs [IDS…] [--force] [--date YYYY-MM-DD]`**
The website's PDF copies: for each published paper, picks the file the PDF icon may open (§7.1), adds the notice to green author copies, removes a preprint server's stamp, compresses (§7.2), and writes it. Unchanged papers are reused (by the source file's content, not its date).
- `IDS`: only these papers (others keep their entries). `--force`: rebuild all. `--date`: pretend today is that day (preview an embargo ending).
- Reads `data/`, `files/<ID>/*.pdf`. Writes `build/web/pdfs/<ID>.pdf`, `build/web/pdfs.json` (manifest), `build/reports/web-pdfs.md`. Removes copies no longer hosted. Needs `gs` and `typst`.
- Terminal flags: `FAILED`, `STAMP` (identifying download stamp in a publisher PDF), `PREPRINT` (author.pdf is the preprint), embargoes ending within 90 days.

**`acad build md [IDS…] [--force] [--formulas/--no-formulas] [--list]`**
Full text for LLMs (§7.3), with docling. Only new or changed PDFs are converted; papers with equations get a second pass that writes them as LaTeX.
- `IDS`: only these. `--force`: convert again even if unchanged. `--no-formulas`: skip the slow equation pass (a later normal run adds it). `--list`: only show what would be converted.
- Reads `data/`, `files/<ID>/publisher.pdf` (or `author.pdf`, `pmc.pdf`). Writes `files/<ID>/fulltext.md` (the only command that writes into `files/`), `build/reports/fulltext.md`; removes the file of a paper that left the corpus. Needs the `pdf2md` extra.

**`acad build web`**
The website's publication data: papers (published, accepted, in press), posted preprints, theses; fields chosen one by one, so private fields can't leak. Each record has authors (with you/mentee/equal flags), venue, dates, IDs, links (DOI, PubMed, PMC, code, video, the PDF icon's target), OA status, abstract, awards, commentaries, preprint ↔ paper links, a citation in HTML and plain text, and a BibTeX string.
- Reads `data/`, `build/web/pdfs.json` (run `build pdfs` first, else no PDF icons). Writes `build/web/publications.json`.

**`acad build orcid [--since YYYY-MM-DD]`** / **`acad build zotero [--since YYYY-MM-DD]`**
BibTeX of published journal articles and conference papers, posted preprints, theses. ORCID: ASCII with LaTeX escapes. Zotero: UTF-8, acronyms in titles protected (`{fMRI}`), city/state/country in `address`.
- `--since`: only works that first appeared (online date, else published date) on or after that day.
- Writes `build/orcid/works.bib` / `build/zotero/works.bib`.

**`acad build llm`**
The LLM corpus: `index.md` (every work with its citation, grouped; manuscripts with their status; links to full texts) and `papers/<ID>.md` (copies of every `fulltext.md`). Rebuilt from scratch.
- Reads `data/`, `files/<ID>/fulltext.md`. Writes `build/llm/`. Lists papers still without a `fulltext.md`.

**`acad build stats [--date YYYY-MM-DD]`**
Statistics (§7.4): authorship by career stage, mentee output, citations, computed numbers.
- Reads `data/`, all snapshots in `data/metrics/`. Writes `build/reports/stats.md`, `build/reports/stats.html`.

**`acad build all [--md]`**
`build cv harvard` → `build pdfs` → `build web` → `build orcid` → `build zotero` → `build stats` → (`build md` with `--md`) → `build llm`. Stops at the first failure. Offline only.

### Publishing

**`acad sync-web --dest FOLDER [--pdf-dir FOLDER] [--write]`**
Copies `build/web/publications.json` to `--dest` and the hosted PDFs to `--pdf-dir` (default `<dest>/pdfs`), only those new or changed (compared by content); PDFs in the website's PDF folder that are no longer hosted are removed.
- Without `--write`: lists the changes only. `--write`: applies them. Nothing outside those two folders is touched.

### Maintenance

**`acad init <folder> [--example]`**
Creates a record folder: `data/` with a starter `profile.yaml` and an empty `people.yaml`, `cv/harvard/` (settings and a narrative to fill in), `.gitignore`, `.env.example`, and the editor schemas. `--example` copies the example record instead. Refuses a folder that already has `data/`.

**`acad schema`**
Regenerates `schemas/*.json` and `.vscode/settings.json` (editor autocomplete), including `people-names.schema.json` (the names from `people.yaml` that the editor suggests). Run it after updating `acad`, so new fields are suggested.

---

## Part 5. Which record appears where

| Record | Harvard CV | Website JSON | ORCID / Zotero | Full-text markdown | LLM index | Statistics |
|---|---|---|---|---|---|---|
| Journal article / conference paper, published | ✓ | ✓ | ✓ | ✓ (`publisher.pdf`) | ✓ | ✓ |
| … accepted / in press | ✓ ("In press") | ✓ | – | ✓ once it has a PDF | ✓ | ✓ |
| … in preparation / submitted / revision | – | – | – | – | ✓ (with status) | under review; mentee counts |
| … on hold | – | – | – | – | ✓ (with status) | – |
| Letter, case report, editorial, review | ✓ (letters and case reports in their own sections) | ✓ | ✓ | ✓ | ✓ | ✓ (counted as papers) |
| Preprint, posted, paper not out | ✓ | ✓ | ✓ | ✓ (`author.pdf`) | ✓ | ✓ |
| Preprint, posted, paper out | – | ✓ (linked to the paper) | ✓ | – | ✓ | citations added to the paper |
| Abstract | last 3 years, not followed, not a selected oral (award winners always) | – | – | – | ✓ | ✓ |
| Thesis | ✓ | ✓ | ✓ | – | ✓ | – |
| Talk | ✓ | – | – | – | – | – |

---

## Part 6. Outputs and reports

### 6.1 Generated files

| File | Made by | Read by |
|---|---|---|
| `build/cv/harvard.pdf`, `harvard-data.json` | `build cv harvard` | you |
| `build/web/pdfs/<ID>.pdf`, `build/web/pdfs.json` | `build pdfs` | `build web`, `sync-web` |
| `build/web/publications.json` | `build web` | `sync-web`, the website |
| `build/orcid/works.bib`, `build/zotero/works.bib` | `build orcid`, `build zotero` | ORCID, Zotero |
| `build/llm/index.md`, `build/llm/papers/` | `build llm` | your LLM tool |
| `files/<ID>/fulltext.md` | `build md` | `build llm` |
| `data/metrics/openalex-<date>.yaml` | `metrics` | `build stats`, computed CV numbers |
| `build/cache/http/` | every 🌐 command except `metrics` | the same commands, unless `--refresh` |
| `schemas/people-names.schema.json` | `people` commands, `schema` | your editor (name suggestions) |
| `build/people/seed.yaml` | `people seed` | you (one-time review sheet) |

Everything in `build/` can be deleted and rebuilt (the cache only saves time). `build/bakeoff/` is left over from the converter comparison and can be deleted.

### 6.2 Reports (`build/reports/`)

| Report | Made by | What to do with it |
|---|---|---|
| `missing-files.md` / `.csv` | `files missing` | Collect the listed PDFs (links included) |
| `web-pdfs.md` | `build pdfs` | Replace stamped publisher PDFs; replace preprint-as-author copies when the accepted manuscript turns up; note embargoes ending |
| `fulltext.md` | `build md` | Papers waiting for a PDF, failures, equation counts |
| `enrich.md` | `enrich` | Fix conflicts by hand or with `--take` |
| `audit.md` | `audit` | Fix differences by hand; spelling variants with `people check` / `people rename` |
| `people-seed.md` | `people seed --apply` | The one-time list of names corrected by the seed |
| `oa-check.md`, `oa-review.csv` | `oa-check` | Correct the sheet, then `--apply` it |
| `venues.md` | `venues fetch` | Check changed policies; add missing `policy_url`s |
| `stats.html`, `stats.md` | `build stats` | Read |

---

## Part 7. How the rules work

### 7.1 Open access and the website's PDF icon

Each published paper's `oa` is your decision; venue data only suggests it.

- `gold`: the publisher's version is open under an open licence (fully OA journal, or OA bought).
- `green`: your accepted manuscript may go on your own website after `embargo` months (0 = at once). A route only to PMC or an institutional repository doesn't count.
- `bronze`: free to read at the publisher without an open licence, after `embargo` months.
- `closed`: none of these.

`embargo` is only for green and bronze, and counts from the online date (else the published date; a partial date from the end of its month or year). `oa.web` overrides the choice: `publisher` / `author` / `pmc` host that file (the embargo still applies), `link` opens `oa.link`, `none` removes the icon.

What the icon opens, decided at every build from `oa`, the files present and today's date (nothing is stored):

| `oa` | Hosted copy (first one present) | If none |
|---|---|---|
| gold | `publisher.pdf` → `author.pdf` → `pmc.pdf` | PMC copy online |
| green, embargo over | `author.pdf` (with notice) → `pmc.pdf` | PMC copy online |
| green, embargo running; bronze; closed | none (free to read is not permission to re-host) | PMC copy online |

"PMC copy online" needs `ids.pmcid`; for papers published before 2025-07-01 it counts only 12 months after publication.

**Venues.** `data/venues.yaml` has one entry per journal or conference series. `policy_url` (you add it) points to the Open Policy Finder page; `venues fetch` stores the policy routes and fills `model`, `oa_default`, `embargo_default`, which pre-fill new papers only. `notice` holds wording a publisher requires on self-archived manuscripts (placeholders `{journal}`, `{year}`, `{doi}`, `{publisher}`).

**`oa-check` suggestions.** In a fully OA venue, a Creative Commons licence on the publisher's version means gold. In a hybrid or subscription journal a listed licence isn't trusted (you say whether OA was bought). Otherwise the venue policy decides: a website route for the accepted manuscript without a fee gives green with its embargo, else closed. A closed suggestion that OpenAlex finds free to read becomes bronze.

### 7.2 Web PDF copies

- **Notice:** a green `author.pdf` gets a banner on page 1 ("Accepted manuscript. Published in *Journal* … Final version: https://doi.org/…", the page shrunk slightly to make room) and a footer with the DOI on every page. A preprint used as the author copy is labelled "Author's version (preprint)", with the bioRxiv/medRxiv/arXiv stamp removed.
- **Compression** (images only; text, links and page size kept):

  | Papers | Images | JPEG quality | Size cap | Original kept if saving below |
  |---|---|---|---|---|
  | You are first, co-first, last or co-last author | 300 dpi | 90 | none | 10% |
  | Others | 200 dpi; 150 dpi if over 5 MB | 85; 80 | 5 MB | 5% |

- **Rebuilds** happen only when the source file's content (SHA-256), the rule, the notice or the pipeline version changes. Your `files/` are never altered.
- **Checks:** a publisher PDF stamped with a name, institution or IP address ("Downloaded … by Harvard University") is flagged; anonymous stamps are fine.

### 7.3 Full-text markdown

- **Which papers:** published journal articles and conference papers of any genre, accepted/in-press papers once they have a PDF, and posted preprints whose paper is not out. Not abstracts, theses, talks or manuscripts.
- **Source:** `publisher.pdf` (else `pmc.pdf`, else `author.pdf`); preprints use `author.pdf` with the server stamp removed first.
- **Content:** one markdown file with a YAML header (id, title, authors, type, genre, status, peer reviewed, venue, date, DOI, PMID, source and its SHA-256, converter version, equation count, date). Tables kept; figures reduced to their caption; display equations as LaTeX; page furniture (licence lines, download stamps) removed.
- **Reconversion** only when the source PDF changes (or `--force`). Known limit: in a few older papers the PDF's own text scrambles some inline maths symbols, shown as �; the prose is unaffected.
- **Converter:** docling (chosen over marker in a comparison: cleaner tables and numbers). Its models (about 1.2 GB) download once into `~/.cache/huggingface`.

### 7.4 Statistics

- **Career stages** come from your files: one per degree (consecutive degrees at one school merge: an M.S. earned on the way to a Ph.D. folds into it), one per training position, one per faculty appointment; each lasts until the next starts. A work counts in the stage of its date: papers the online date (else published), abstracts the meeting date, manuscripts the submission date.
- **Your role:** first = first or co-first (a sole author is first); senior = last or co-senior; middle = anything else.
- **Mentee output:** papers (and first-authored ones), abstracts, unpublished preprints, under review, in preparation, from `mentee: true` flags; the CV uses the same counts.
- **Citations:** each work counted once (a preprint's citations added to its paper, unless OpenAlex already merged them; abstracts left out); h-index and i10 over those. OpenAlex's own profile numbers are shown alongside; OpenAlex counts somewhat lower than Google Scholar. From the second snapshot on, the change per paper is shown.
- **Adding a statistic:** one function decorated with `@report` in `src/acad/stats/reports.py`, returning a `Section` of `Table`s and `Chart`s; the writers lay it out.

### 7.5 Outside services

| Service | Used by | What is sent |
|---|---|---|
| Crossref | `add doi`, `enrich`, `audit`, `venues sync` | DOIs, contact email |
| NCBI ID converter | `add doi`, `enrich` | DOIs, contact email |
| OpenAlex | `oa-check`, `venues fetch`, `metrics` | DOIs, ORCID, contact email |
| Open Policy Finder pages | `venues fetch` | the page address only (anonymous) |

The contact email is `ACAD_CONTACT_EMAIL` in `.env`. Answers are cached in `build/cache/http/`; `--refresh` asks again (`metrics` always asks).

---

## Part 8. Setup, environment, troubleshooting

### 8.1 Setup on a new machine

Install the helpers and `acad` as in the Quick start (steps 1 and 2). Your record folder comes from your own git repository; PDFs in `files/` are not in git, so copy or sync them yourself. Then create `.env` from `.env.example` (step 7).

`acad build md` (full-text markdown for LLMs) needs docling, which is large (PyTorch). Install `acad` with it only if you want that command:

```bash
uv tool install --force "acad[pdf2md] @ git+https://github.com/silencer1127/academic_record_template@v0.1.2"
```

**Running the tool from a checkout instead.** To try changes to the code on your own record, make your record folder a uv project that depends on a local clone of this repository (`pyproject.toml` in the record folder):

```toml
[project]
name = "my-record"
version = "0"
requires-python = ">=3.12"
dependencies = ["acad"]

[tool.uv]
package = false

[tool.uv.sources]
acad = { path = "../academic_record_template", editable = true }
```

Then `uv sync` there, and run every command as `uv run acad …`: code changes in the clone take effect at once.

### 8.2 Troubleshooting

| Symptom | Fix |
|---|---|
| `N validation errors; run acad validate first` | Run `acad validate`; each line gives file:line |
| `command not found: acad` | `uv tool update-shell`, then open a new terminal window |
| `typst not found` / `ghostscript not found` | `brew install typst ghostscript` |
| `docling is not installed` | `acad`: reinstall it with `[pdf2md]` (§8.1). `uv run acad`: `uv sync --extra pdf2md` |
| `ACAD_CONTACT_EMAIL is not set` | Create `.env` from `.env.example` |
| A 🌐 command shows old answers | Add `--refresh` |
| Website shows no PDF icons | Run `acad build pdfs` before `acad build web` |
| A paper has no PDF icon | `build/reports/web-pdfs.md` says why (embargo, missing file); `acad files missing` lists files to add |
| A `{{name}}` is "not defined" | Add it to `facts.yaml`, or use a computed name (list in §3.8) |
| A mentee's counts look wrong | Check `mentee: true` on the author and the mentee's `person` in `mentees.yaml` |
| A name warning | `acad people check` (§2.13) |
| `'Doe' is not a "Last, Given" name; inside [ ] put each name in quotes` | In `people.yaml`, write one name per line with `- `, or quote names inside `[ ]` |
| Two `people.yaml` entries "look like the same person" | Merge with `acad people rename`, or add `not:` (§2.13) |
| A CV abstract or preprint vanished | It now has a `followed_by` target that is accepted or published, or fell out of the abstract window |
| `acad add doi` says Crossref doesn't know the DOI | arXiv/Zenodo DOIs: add the record by hand (§2.3) |
| `acad build md` was interrupted | Run it again; it resumes |

### 8.3 Editing YAML with autocomplete

`schemas/` holds a JSON Schema for every data file, and `.vscode/settings.json` maps them to the files (both written by `acad init` and `acad schema`). With the **YAML** extension (Red Hat) in VS Code, you get field suggestions, allowed values and mistakes underlined as you type. In Sublime Text, the LSP-yaml package can use the same schemas.

Person-name fields (authors, editors, presenter, thesis advisors and committee, a mentee's `person`) suggest the names in `people.yaml`, accents included, so you can pick one instead of typing it. The list is `schemas/people-names.schema.json`; it follows `people.yaml` whenever a `people` command runs (after a hand edit: `acad people sort`). Any text is still accepted.

### 8.4 Development

In a clone of this repository:

```bash
uv sync --extra pdf2md
```

```bash
uv run pytest
```

```bash
uv run ruff check src tests
```

Tests use `tests/fixtures/sample/` (a small fictional database) and the example record; they never go online. A new data field gets an example in `src/acad/assets/example/`. Code layout and the rules for changes are in [CLAUDE.md](CLAUDE.md).
