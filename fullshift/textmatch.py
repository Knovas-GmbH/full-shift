# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Text matching exactly as docs/06-pass-rules.md 6.0 defines it.

Normalisation keeps a map from every normalised character back to its offset
in the original text, so that occurrences found in normalised text can be
compared with gold spans, which use original offsets.
"""

from __future__ import annotations

import re
import unicodedata
from array import array
from collections import Counter

_MAP = {"’": "'", "‘": "'", "“": '"', "”": '"',
        "–": "-", "—": "-"}
_SOFT_HYPHEN = "­"
_WORD = re.compile(r"\w+")
_NUMBER = re.compile(r"\d+(?:[.,'](?=\d)\d+)*")
_BRACKETED_NUMBER = re.compile(r"\[\s*\d+\s*\]")


def normalize_map(text: str) -> tuple[str, array]:
    """Normalised text and, per normalised character, its original offset."""
    text = text or ""
    out: list[str] = []
    index = array("i")
    i, n = 0, len(text)
    pending_space = -1
    while i < n:
        c = text[i]
        if c.isspace():
            if pending_space < 0:
                pending_space = i
            i += 1
            continue
        if c == _SOFT_HYPHEN:
            i += 1
            continue
        j = i + 1
        while j < n and unicodedata.combining(text[j]):
            j += 1
        cluster = unicodedata.normalize("NFC", text[i:j])
        cluster = "".join(_MAP.get(ch, ch) for ch in cluster).lower().replace(_SOFT_HYPHEN, "")
        if pending_space >= 0:
            if out:
                out.append(" ")
                index.append(pending_space)
            pending_space = -1
        for ch in cluster:
            out.append(ch)
            index.append(i)
        i = j
    return "".join(out), index


def normalize(text: str) -> str:
    return normalize_map(text)[0]


def tokens(text: str) -> list[str]:
    """Tokens of a text (normalised first)."""
    return _WORD.findall(normalize(text))


def token_f1(predicted: str, gold: str) -> float:
    p, g = tokens(predicted), tokens(gold)
    if not p or not g:
        return 0.0
    common = sum((Counter(p) & Counter(g)).values())
    if common == 0:
        return 0.0
    precision, recall = common / len(p), common / len(g)
    return 2 * precision * recall / (precision + recall)


def contains(haystack: str, needle: str) -> bool:
    """Normalised needle is a substring of normalised haystack (empty never matches)."""
    n = normalize(needle)
    return bool(n) and n in normalize(haystack)


def numbers(text: str) -> list[str]:
    """Numbers of a text as digit strings, separators removed, bracketed markers ignored."""
    t = _BRACKETED_NUMBER.sub(" ", normalize(text))
    return [re.sub(r"\D", "", m) for m in _NUMBER.findall(t)]


def whole_word(value: str, text: str) -> bool:
    v, t = tokens(value), tokens(text)
    if not v:
        return False
    for i in range(len(t) - len(v) + 1):
        if t[i:i + len(v)] == v:
            return True
    return False


_SPACED_NUMBER = re.compile(r"(?<![\d.,'])\d{1,3}(?: \d{3})+(?!\d)")
_THOUSANDS = re.compile(r"\d{1,3}(?:([.,'])\d{3})(?:\1\d{3})*")
_DECIMAL = re.compile(r"(\d+|\d{1,3}(?:[.,']\d{3})+)[.,](\d+)")
_VALUE_TOKEN = re.compile(r"\d+(?:[.,'](?=\d)\d+)*|[^\W_]+(?:\+\+|#(?!\w))?|[%€$£]")
_SAME_SIGN = {"percent": "%", "prozent": "%", "eur": "€", "euro": "€", "usd": "$"}


def _plain_number(number: str) -> str:
    """One spelling per number: 1'000 and 1,000 are 1000, 1.50 and 1,5 are 1.5. Other forms (dates, versions) stay."""
    if _THOUSANDS.fullmatch(number):
        return re.sub(r"\D", "", number)
    decimal = _DECIMAL.fullmatch(number)
    if decimal:
        return (re.sub(r"\D", "", decimal[1]) + "." + decimal[2]).rstrip("0").rstrip(".")
    return number


def value_tokens(text: str) -> list[str]:
    """Tokens for comparing values. Numbers get one spelling (1'000, 1,000, 1 000 and 1000 are the same; 1.50 is not
    150), a percent or currency sign counts, and Markdown emphasis (also with underscores) does not."""
    t = _SPACED_NUMBER.sub(lambda m: m.group().replace(" ", ""), normalize(text))
    return [_SAME_SIGN.get(w, w) for w in _VALUE_TOKEN.findall(_NUMBER.sub(lambda m: _plain_number(m.group()), t))]


def find_values(values: dict[str, list[str]], text: str) -> set[str]:
    """Keys whose value (one of its spellings) stands in the text as whole words. Longer spellings are read
    first and use up their words, so "Annex A 1" does not also count as "Annex A"."""
    words = value_tokens(text)
    spellings = sorted(((value_tokens(s), key) for key, ss in values.items() for s in ss),
                       key=lambda x: -len(x[0]))
    found: set[str] = set()
    for wanted, key in spellings:
        n = len(wanted)
        for i in range(len(words) - n + 1) if n else ():
            if words[i:i + n] == wanted:
                found.add(key)
                words[i:i + n] = [""] * n
    return found


_MONTH = (r"(?:jan(?:uar|uary)?|feb(?:ruar|ruary)?|m(?:ä|ae)rz|mar(?:ch)?|apr(?:il)?|mai|may|jun[ie]?|jul[iy]?|aug(?:ust)?"
          r"|sep(?:t(?:ember)?)?|o[ck]t(?:ober)?|nov(?:ember)?|de[cz](?:ember)?)\b\.?")
_LIST_MARK = re.compile(r"^[ \t>]*(?:[-*+][ \t]+)?(?:\*\*)?\d{1,3}[.)](?:\*\*)?[ \t]|^[ \t]*\|[ \t]*\d{1,3}[ \t]*\|", re.M)
_NO_COUNT = [re.compile(x) for x in (
    r"\[\s*\d+(?:\s*,\s*\d+)*\s*\]",                                                  # citation markers
    r"\b\d{4}-\d{2}-\d{2}\b", r"\b\d{1,2}\. ?\d{1,2}\.(?: ?\d{4}| ?\d{2})?(?!\d)",      # dates
    rf"\b\d{{1,2}}(?:\.|st|nd|rd|th)? (?:of )?{_MONTH}(?:,? \d{{4}}\b)?",
    rf"\b{_MONTH} (?:\d{{1,2}}(?:st|nd|rd|th)?,? )?\d{{4}}\b", rf"\b{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?\b(?! \w)",
    r"\b(?:in|im jahr|seit|since|stand|by|until|bis|ab|from|per|year|jahr|of) (?:19|20)\d{2}\b",
    r"\b\d{1,2}:\d{2}\b",
    r"(?:\b(?:chf|eur|usd|fr\.)|[€$£]) ?\d[\d.,' ]*", r"\b\d[\d.,']* ?(?:%|prozent\b|percent\b|chf\b|eur\b|usd\b|[€$£])",
    r"\b[^\W\d_]\w*(?:-\w+)*-\d[\w.-]*",                                              # ids: DEC-12, SS-1232
)]
_COUNT_WORDS = {w: str(n) for words in (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty",
    "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn "
    "achtzehn neunzehn zwanzig") for n, w in enumerate(words.split())}
_NONE = re.compile(r"\bthere (?:are|is|were|was) (?:currently |now )?(?:no|none)\b|\bnone\b|\bfound no\b"
                   r"|\b(?:es gibt|gibt es|sind|ist|habe ich)(?: \w+){0,3}? kein(?:e[nrs]?)?\b|\bkeine einzige[nrs]?\b")
_ONE = re.compile(r"\b(?:genau|nur|bloss|lediglich) eine?[nrs]?\b|\beine?[nrs]? einzige[nrs]?\b")
_WORDS = re.compile(r"(?<![\w-])(?!(?:one|eins) (?:of|von|another)\b)(?<!no )(?:" + "|".join(_COUNT_WORDS) + r")(?![\w-])")
_WHOLE = re.compile(r"(?<![\w.,'])\d+(?:[.,'](?=\d)\d+)*(?!\w)")


def stated_counts(text: str, leave_out: list[str] = ()) -> list[int]:
    """The counts a text states, in its order: whole numbers and the words for 0 to 20 in German and English. List
    numbering, citation markers, dates, amounts of money, percentages, decimals and ids are no counts, nor are the
    texts to leave out (ids of sources)."""
    t = normalize(_LIST_MARK.sub(" ", text or ""))
    for i in sorted(filter(None, map(normalize, leave_out)), key=len, reverse=True):
        t = re.sub(rf"(?<!\w){re.escape(i)}(?!\w)", " ; ", t)
    t = re.sub(r"[*_`]+", "", t)
    for pattern in _NO_COUNT:
        t = pattern.sub(" ; ", t)
    t = _ONE.sub(" 1 ", _NONE.sub(" 0 ", t))
    t = _WORDS.sub(lambda m: _COUNT_WORDS[m.group()], t)
    t = _SPACED_NUMBER.sub(lambda m: m.group().replace(" ", ""), t)
    numbers_ = [_plain_number(m) for m in _WHOLE.findall(t)]
    return [int(n) for n in numbers_ if n.isdecimal() and len(n) < 16]


def overlap(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))


class NormDoc:
    """A document's normalised text, with the offset map built on first use."""

    __slots__ = ("text", "_norm", "_map")

    def __init__(self, text: str):
        self.text = text
        self._norm: str | None = None
        self._map: array | None = None

    @property
    def norm(self) -> str:
        if self._norm is None:
            self._norm, self._map = normalize_map(self.text)
        return self._norm

    def stands(self, needle: str) -> bool:
        n = normalize(needle)
        return bool(n) and n in self.norm

    def occurrences(self, needle: str) -> list[tuple[int, int]]:
        """Every place the needle stands, as (start, end) original offsets."""
        n = normalize(needle)
        if not n:
            return []
        hay = self.norm
        found, pos = [], hay.find(n)
        while pos >= 0:
            start = self._map[pos]
            end = self._map[pos + len(n) - 1] + 1
            found.append((start, end))
            pos = hay.find(n, pos + 1)
        return found
