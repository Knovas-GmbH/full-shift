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


def value_tokens(text: str) -> list[str]:
    """Tokens with every number as its digits only, so 1'000, 1,000 and 1000 are one token."""
    return _WORD.findall(_NUMBER.sub(lambda m: re.sub(r"\D", "", m.group()), normalize(text)))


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
