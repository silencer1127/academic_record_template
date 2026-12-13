# Changelog

Install a release with `uv tool install --force git+https://github.com/silencer1127/academic_record_template@<version>`. After updating, run `acad schema` and `acad validate` in your record folder.

## v0.1.1 (2026-12-12)

- A command run outside a record folder prints one line saying so (and how to create one) instead of a Python traceback.

## v0.1.0 (2026-12-12)

First public release.

- The record: YAML files in `data/` (publications, talks, CV sections, people, venues), validated with file:line messages.
- Harvard Medical School CV (Typst), with the layout and fonts bundled.
- Website publication data and web PDF copies by open-access status; ORCID and Zotero BibTeX; full-text markdown and an index for LLMs; statistics.
- Crossref, NCBI and OpenAlex: `add doi`, `enrich`, `audit`, `oa-check`, `metrics`.
- One spelling per person: `people check`, `people rename`.
- `acad init` creates an empty record or a copy of the example record.
