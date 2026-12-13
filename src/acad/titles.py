"""Sentence case for titles from outside services, keeping acronyms and names (fMRI, ADHD,
BrainSync, Alzheimer).

Our titles are in sentence case: first word capitalized, and the first word after a colon,
question mark or full stop; everything else lower case except known terms. Known terms come
from two places:

  TERMS        below: a starter list of acronyms and names (edit freely)
  your titles  every word in data/publications/ written with an inner capital (fMRI, BrainSync,
               SEEG) or capitalized mid-title (Gaussian), unless the same word also appears in
               lower case ('FAST graph' vs. 'fast activity'). Your spelling beats the starter
               list, and fixing one title by hand teaches the tool that term for later lookups.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

TERMS = """
I I'm AI CT DTI EEG ECoG fMRI fNIRS iEEG MEG MRI PET SEEG tDCS TMS tFUS DBS BCI
ADHD ALS COVID DNA RNA TBI ICU EZ HCP HBCD ABCD UK USA NIH
Alzheimer Parkinson Huntington Bayesian Gaussian Markov Fourier Laplacian Hilbert Wilson
Granger Kalman Euclidean Riemannian Monte Carlo Boltzmann Bonferroni Pearson Spearman
FreeSurfer BrainSuite BrainSync MATLAB Python
""".split()

_WORD = re.compile(r"[^\W_][\w'’]*")
# What may come before the first word of a sentence: the start, or ': ' '? ' '! ' '. ',
# then perhaps an opening quote or bracket. ('1.0' and 'Group-wise' don't count.)
_SENTENCE_END = re.compile(r"(^|[:?!][\"'”’]?\s*|\.\s+)[\"'“‘(\[]*$")


def _base(word: str) -> tuple[str, str]:
    """'Alzheimer's' -> ('Alzheimer', "'s")."""
    m = re.match(r"^(.*?)(['’][sS]?)$", word)
    return (m.group(1), m.group(2).lower()) if m and m.group(1) else (word, "")


def _inner_capital(word: str) -> bool:
    return any(c.isupper() for c in word[1:])


def _starts_sentence(text: str, pos: int) -> bool:
    return bool(_SENTENCE_END.search(text[:pos]))


def known_terms(titles: Iterable[str] = ()) -> dict[str, str]:
    """lower-case word -> canonical spelling, from TERMS and from `titles` (our own records)."""
    titles = list(titles)
    lower_seen: set[str] = set()
    candidates: Counter[str] = Counter()
    for title in titles:
        for m in _WORD.finditer(title):
            word, _ = _base(m.group())
            if word.islower():
                lower_seen.add(word)
            elif _inner_capital(word) and len(word) > 1:
                candidates[word] += 1
            elif word[0].isupper() and len(word) > 1 and not _starts_sentence(title, m.start()):
                candidates[word] += 1
    terms = {word.lower(): word for word in TERMS}
    for word, _n in candidates.most_common()[::-1]:  # the most frequent spelling wins
        if word.lower() in lower_seen:
            continue  # 'FAST' in a name but 'fast' elsewhere: not a term
        terms[word.lower()] = word  # your spelling wins over the starter list
    return terms


_PUNCTUATION = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
                              "\u2014": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"',
                              "\u201d": '"', "\u00a0": " "})


def plain_punctuation(title: str) -> str:
    """Typographic dashes, quotes and spaces -> ASCII (our titles are plain)."""
    return title.translate(_PUNCTUATION)


def sentence_case(title: str, terms: dict[str, str] | None = None) -> str:
    """'A Network-Based Approach to Study of Adhd Using Fmri' ->
    'A network-based approach to study of ADHD using fMRI'. Titles already in sentence case
    only get their known terms corrected."""
    terms = known_terms() if terms is None else terms
    letters = [c for c in title if c.isalpha()]
    shouting = bool(letters) and sum(c.isupper() for c in letters) > 0.8 * len(letters)

    def fix(m: re.Match[str]) -> str:
        word, suffix = _base(m.group())
        known = terms.get(word.lower())
        if known is not None:
            out = known
        elif shouting:
            out = word.lower()
        elif _inner_capital(word):
            out = word  # an acronym or a CamelCase name we don't know yet: keep it
        else:
            out = word.lower()
        if _starts_sentence(title, m.start()) and out[:1].islower() and \
                not _inner_capital(out):  # 'fMRI', 'rfDemons' stay as they are
            out = out[0].upper() + out[1:]
        return out + suffix

    return _WORD.sub(fix, title)
