# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""The ring 1 floor: Okapi BM25 over whole documents, with an analyser for
German and English (lower case, stop words, Snowball stemming).

It ranks one unit per corpus document, as BEIR's BM25 baselines do, so it is
scored on the same unit as the systems it is compared with. Stemming needs the
`snowballstemmer` package (extra `ring1`); without it the floor still runs and
says so in its info. Standard Okapi parameters k1 = 0.9, b = 0.4 (Anserini's
defaults for BEIR)."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from ..harness.adapter import Adapter

_WORD = re.compile(r"\w+", re.UNICODE)

STOP = {
    "de": set("""aber alle allem allen aller alles als also am an ander andere anderem anderen anderer anderes
        auch auf aus bei bin bis bist da damit dann das dass dein deine dem den der des dessen dich die dies diese
        diesem diesen dieser dieses dir doch dort du durch ein eine einem einen einer eines einig er es etwas euer
        eure für hab habe haben hat hatte hatten hier hin hinter ich ihm ihn ihnen ihr ihre im in indem ins ist
        jede jedem jeden jeder jedes jene jenem jenen jener jenes jetzt kann kein keine keinem keinen keiner können
        könnte machen man manche mein meine mich mir mit muss musste nach nicht nichts noch nun nur ob oder ohne
        sehr sein seine sich sie sind so solche soll sollte sondern sonst über um und uns unser unter viel vom von
        vor während war waren warst was weg weil weiter welche welchem welchen welcher welches wenn werde werden wie
        wieder will wir wird wirst wo wollen wollte würde würden zu zum zur zwar zwischen""".split()),
    "en": set("""a about above after again against all am an and any are as at be because been before being below
        between both but by can could did do does doing down during each few for from further had has have having he
        her here hers herself him himself his how i if in into is it its itself just me more most my myself no nor
        not now of off on once only or other our ours ourselves out over own same she should so some such than that
        the their theirs them themselves then there these they this those through to too under until up very was we
        were what when where which while who whom why will with would you your yours yourself yourselves""".split()),
}
_STEMMER_NAME = {"de": "german", "en": "english"}


class Analyzer:
    def __init__(self, language: str):
        self.language = language if language in STOP else "en"
        self.stop = STOP[self.language]
        try:
            import snowballstemmer  # type: ignore
            self._stem = snowballstemmer.stemmer(_STEMMER_NAME[self.language]).stemWord
            self.stemming = True
        except ImportError:
            self._stem = lambda w: w
            self.stemming = False
        self._cache: dict[str, str] = {}

    def __call__(self, text: str) -> list[str]:
        text = unicodedata.normalize("NFKC", text or "").lower()
        out = []
        for w in _WORD.findall(text):
            if w in self.stop or (len(w) == 1 and not w.isdigit()):
                continue
            s = self._cache.get(w)
            if s is None:
                s = self._stem(w)
                if len(self._cache) < 500_000:
                    self._cache[w] = s
            out.append(s)
        return out


class DocBM25:
    def __init__(self, analyzer: Analyzer, k1: float = 0.9, b: float = 0.4):
        self.an, self.k1, self.b = analyzer, k1, b
        self.lengths: dict[str, int] = {}
        self.postings: dict[str, dict[str, int]] = defaultdict(dict)

    def add(self, doc_id: str, text: str) -> None:
        self.remove(doc_id)
        toks = self.an(text)
        self.lengths[doc_id] = len(toks)
        for t, n in Counter(toks).items():
            self.postings[t][doc_id] = n

    def remove(self, doc_id: str) -> None:
        if self.lengths.pop(doc_id, None) is not None:
            for post in self.postings.values():
                post.pop(doc_id, None)

    def search(self, query: str, k: int) -> list[tuple[str, float]]:
        n = len(self.lengths)
        if not n:
            return []
        avg = sum(self.lengths.values()) / n or 1.0
        scores: dict[str, float] = defaultdict(float)
        for t in set(self.an(query)):
            post = self.postings.get(t)
            if not post:
                continue
            idf = math.log(1 + (n - len(post) + 0.5) / (len(post) + 0.5))
            for d, tf in post.items():
                scores[d] += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * self.lengths[d] / avg))
        return sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:k]


class Ring1BM25Adapter(Adapter):
    """BM25 floor behind the adapter protocol: one index per language, job type `rank`.

    Documents carry the set name in their id (`<set>--<id>`); the language of a set is
    given with `set_languages` by the ring 1 runner, else guessed as English."""

    name = "ring1-bm25"

    def __init__(self):
        self.languages: dict[str, str] = {}
        self.indexes: dict[str, DocBM25] = {}
        self.where: dict[str, str] = {}

    def set_languages(self, languages: dict[str, str]) -> None:
        self.languages = dict(languages)

    def _lang(self, doc_or_set: str) -> str:
        return self.languages.get(doc_or_set.split("--", 1)[0], "en")

    def _index(self, lang: str) -> DocBM25:
        if lang not in self.indexes:
            self.indexes[lang] = DocBM25(Analyzer(lang))
        return self.indexes[lang]

    def info(self) -> dict[str, Any]:
        stemming = all(ix.an.stemming for ix in self.indexes.values()) if self.indexes else None
        return {"name": "BM25 (ring 1 floor)", "vendor": "Full Shift", "version": "1",
                "mode": "baseline", "job_types": ["rank"],
                "settings": {"unit": "document", "k1": 0.9, "b": 0.4, "analyser": "lower case, stop words, Snowball",
                             "stemming": stemming},
                "warnings": [] if stemming in (True, None) else ["snowballstemmer not installed: no stemming"]}

    def reset(self) -> None:
        self.indexes.clear()
        self.where.clear()

    def wipe(self) -> dict[str, Any]:
        self.reset()
        return {"ok": True}

    def verify_empty(self) -> dict[str, Any]:
        n = len(self.where)
        return {"ok": n == 0, "documents": n}

    def upsert(self, documents: list[dict[str, Any]]) -> None:
        for d in documents:
            lang = self._lang(d["id"])
            old = self.where.get(d["id"])
            if old and old != lang:
                self.indexes[old].remove(d["id"])
            self._index(lang).add(d["id"], d["text"])
            self.where[d["id"]] = lang

    def delete(self, ids: list[str]) -> None:
        for i in ids:
            lang = self.where.pop(i, None)
            if lang:
                self.indexes[lang].remove(i)

    def ready(self) -> bool:
        return True

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        i = request["input"]
        k = int(i.get("k", 50))
        set_name = i.get("set") or ""
        lang = self.languages.get(set_name) if set_name else None
        hits: list[tuple[str, float]] = []
        for l, ix in self.indexes.items():
            if lang and l != lang:
                continue
            hits += ix.search(i["query"], k)
        hits.sort(key=lambda x: (-x[1], x[0]))
        return {"job_type": "rank", "response": {"documents": [d for d, _ in hits[:k]]}}
