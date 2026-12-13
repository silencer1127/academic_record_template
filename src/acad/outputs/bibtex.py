"""BibTeX for ORCID, Zotero and the website.

One entry builder, three flavours:

  orcid   ASCII with LaTeX escapes (ORCID's importer), standard fields only, no brace
          protection (ORCID shows the braces).
  zotero  UTF-8, standard fields only; capitalised words in titles brace-protected (Zotero
          keeps their case); city/state/country combined into `address`.
  web     like orcid (ASCII, safe in any BibTeX setup) plus brace protection and PMID/PMCID,
          for visitors who cite the paper.

Which works: published journal articles (any genre) and conference papers, posted preprints,
published theses. Never abstracts or manuscripts. The citation key is the record ID.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from acad.cite import place
from acad.models.common import Author, PartialDate
from acad.models.publication import Publication

Flavor = Literal["orcid", "zotero", "web"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
THESIS = {"Ph.D.": "phdthesis", "M.S.": "mastersthesis"}


def exported(pub: Publication) -> bool:
    """In the ORCID and Zotero files."""
    if pub.type in ("journal_article", "conference_paper", "thesis"):
        return pub.status == "published"
    return pub.type == "preprint" and pub.status == "posted"


def since_date(pub: Publication) -> PartialDate | None:
    """The date `--since` compares: when the work first appeared."""
    return pub.date.online or pub.date.published


# ---------------------------------------------------------------------------------------------
# text
# ---------------------------------------------------------------------------------------------

_PUNCT = {"–": "--", "—": "---", "‘": "`", "’": "'", "“": "``",
          "”": "''", " ": "~", " ": " ", "­": ""}


def latex(text: str) -> str:
    """ASCII BibTeX text: LaTeX specials and non-ASCII letters escaped."""
    import logging
    import unicodedata

    from pylatexenc.latexencode import UnicodeToLatexEncoder
    from unidecode import unidecode

    logging.getLogger("pylatexenc").setLevel(logging.ERROR)  # the fallback below is intended
    text = unicodedata.normalize("NFC", text)
    for k, v in _PUNCT.items():
        text = text.replace(k, v)
    # a character LaTeX has no macro for falls back to its closest ASCII (a stray combining
    # mark is dropped)
    enc = UnicodeToLatexEncoder(unknown_char_policy=lambda c: unidecode(c),
                                replacement_latex_protection="braces-almost-all")
    # `~` and the quote ligatures above are meant as LaTeX; escape the rest
    parts = re.split(r"(--+|``|''|`|~)", text)
    return "".join(p if re.fullmatch(r"--+|``|''|`|~", p) else enc.unicode_to_latex(p)
                   for p in parts)


def utf8(text: str) -> str:
    """UTF-8 BibTeX text: only the characters BibTeX itself treats specially are escaped."""
    text = text.replace("­", "")
    return re.sub(r"([&%$#_{}])", r"\\\1", text)


_WORD = re.compile(r"(?<![\w\\{])[A-Za-z0-9]+(?![\w}])")


def protect(title: str) -> str:
    """Brace words whose capitals must survive a style's lowercasing: fMRI, ADHD, BrainSync, 7T
    (a capital after the first character). Run after escaping."""
    return _WORD.sub(lambda m: "{" + m.group(0) + "}"
                     if any(c.isupper() for c in m.group(0)[1:]) else m.group(0), title)


def author(a: Author, esc) -> str:
    return "{" + esc(a.name) + "}" if a.group else esc(a.name)


# ---------------------------------------------------------------------------------------------
# entries
# ---------------------------------------------------------------------------------------------

def _year_month(d: PartialDate | None) -> tuple[str | None, str | None]:
    if d is None:
        return None, None
    return str(d.year), MONTHS[d.month - 1] if d.month else None


def entry(pub: Publication, flavor: Flavor = "orcid") -> str:
    esc = utf8 if flavor == "zotero" else latex
    title = esc(pub.title)
    if flavor in ("zotero", "web"):
        title = protect(title)
    fields: list[tuple[str, str | None]] = [
        ("author", " and ".join(author(a, esc) for a in pub.authors)),
        ("title", title),
    ]
    year, month = _year_month(pub.date.published or pub.date.online)
    pages = (pub.pages or "").replace("–", "-").replace("-", "--") or pub.article_number

    if pub.type == "journal_article":
        kind = "article"
        fields += [("journal", esc(pub.journal.name) if pub.journal else None),
                   ("year", year), ("month", month), ("volume", pub.volume),
                   ("number", pub.issue), ("pages", pages),
                   ("publisher", esc(pub.publisher) if pub.publisher else None)]
        if pub.status in ("accepted", "in_press"):
            fields.append(("note", "In press"))
    elif pub.type == "conference_paper":
        kind = "inproceedings"
        venue = pub.proceedings or pub.event
        start = pub.event.start if pub.event else None
        y2, m2 = _year_month(start)
        fields += [("booktitle", esc(venue.name) if venue else None),
                   ("year", year or y2), ("month", m2 or month), ("pages", pages),
                   ("address", esc(place(pub.event)) or None),
                   ("publisher", esc(pub.publisher) if pub.publisher else None)]
    elif pub.type == "preprint":
        kind = "misc"
        server = pub.server.name if pub.server else None
        fields += [("howpublished", esc(server) if server else None),
                   ("year", year), ("month", month), ("note", "Preprint")]
        if pub.ids.arxiv:
            fields += [("eprint", pub.ids.arxiv), ("archiveprefix", "arXiv")]
    elif pub.type == "thesis":
        info = pub.thesis
        assert info is not None
        kind = THESIS.get(info.degree, "mastersthesis")
        fields += [("school", esc(info.school)), ("year", year),
                   ("address", esc(info.location) if info.location else None)]
        if kind == "mastersthesis" and info.degree != "M.S.":
            fields.append(("type", esc(f"{info.degree} thesis")))
    else:
        raise NotImplementedError(f"no BibTeX entry for {pub.type!r} yet ({pub.id})")

    fields.append(("doi", pub.ids.doi))
    url = pub.links.url if not pub.ids.doi else None
    fields.append(("url", url))
    if flavor == "web":
        fields += [("pmid", pub.ids.pmid), ("pmcid", pub.ids.pmcid)]
    body = ",\n".join(f"  {k} = {v if k == 'month' else '{' + v + '}'}"
                      for k, v in fields if v)
    return f"@{kind}{{{pub.id},\n{body}\n}}\n"


def bibliography(pubs: list[Publication], flavor: Flavor,
                 since: dt.date | None = None) -> tuple[str, list[Publication]]:
    chosen = [p for p in pubs if exported(p)]
    if since:
        chosen = [p for p in chosen if (d := since_date(p)) and d.last_day() >= since]
    chosen.sort(key=lambda p: p.sort_key())
    return "\n".join(entry(p, flavor) for p in chosen), chosen
