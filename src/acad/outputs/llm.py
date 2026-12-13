"""LLM corpus: build/llm/, for grant writing and summaries with any LLM tool.

  build/llm/index.md         every work with its citation, grouped (papers, preprints,
                             manuscripts, abstracts, theses), marking which have full text
  build/llm/papers/<ID>.md   a copy of files/<ID>/fulltext.md (`acad build md`)

This is for your own use, so manuscripts (submitted, in preparation) are listed too; the folder
is rebuilt from scratch each time. Talks are not included.
"""

from __future__ import annotations

import datetime as dt
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from acad.cite import cite
from acad.db import Database
from acad.models.publication import Publication
from acad.outputs.fulltext import FILENAME, plan
from acad.writers import markdown

GROUPS: list[tuple[str, str]] = [
    ("papers", "Published papers (journal and conference)"),
    ("accepted", "Accepted / in press"),
    ("preprints", "Preprints"),
    ("manuscripts", "Manuscripts (not public: submitted, in revision, in preparation, on hold)"),
    ("abstracts", "Conference abstracts"),
    ("theses", "Theses"),
    ("other", "Other"),
]


def group(pub: Publication) -> str:
    if pub.is_manuscript:
        return "manuscripts"
    if pub.type in ("journal_article", "conference_paper"):
        return "papers" if pub.status == "published" else "accepted"
    return {"preprint": "preprints", "abstract": "abstracts", "thesis": "theses"}.get(
        pub.type, "other")


def citation(db: Database, pub: Publication) -> str:
    try:
        c = cite(pub, db.is_me)
    except NotImplementedError:
        return f"{pub.title}."
    text = markdown(c.runs)
    if pub.is_manuscript:
        text += f" [{pub.status.replace('_', ' ')}]"
    return text


@dataclass
class LlmResult:
    out: Path
    papers: list[str] = field(default_factory=list)  # full text copied
    missing: list[str] = field(default_factory=list)  # in the corpus, no fulltext.md yet
    works: int = 0


def build(db: Database, out: Path, today: dt.date | None = None) -> LlmResult:
    today = today or dt.date.today()
    if out.exists():
        shutil.rmtree(out)
    (out / "papers").mkdir(parents=True)
    result = LlmResult(out)
    for pub, _ in plan(db):
        src = db.paths.files / pub.id / FILENAME
        if src.is_file():
            shutil.copyfile(src, out / "papers" / f"{pub.id}.md")
            result.papers.append(pub.id)
        else:
            result.missing.append(pub.id)
    have = set(result.papers)

    pubs = sorted(db.publications.values(), key=lambda p: p.sort_key(), reverse=True)
    result.works = len(pubs)
    name = db.profile.name if db.profile else "the author"
    lines = [
        f"# Works of {name}\n",
        f"Generated {today.isoformat()} from the academic record. {len(pubs)} works; "
        f"{len(have)} have full text in `papers/<ID>.md` (marked **[full text]**). {name}'s "
        "name is in bold in each author list; a superscript * marks equal contribution, ** a "
        f"mentee of {name}.\n",
    ]
    for key, title in GROUPS:
        members = [p for p in pubs if group(p) == key]
        if not members:
            continue
        lines.append(f"\n## {title} ({len(members)})\n")
        for p in members:
            mark = f" **[full text](papers/{p.id}.md)**" if p.id in have else ""
            doi = f" https://doi.org/{p.ids.doi}" if p.ids.doi else ""
            lines.append(f"- `{p.id}`: {citation(db, p)}{doi}{mark}")
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result
