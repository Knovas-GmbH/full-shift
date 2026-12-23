# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Reference systems that ship with the harness: an oracle and a null system
(tests of the harness itself) and BM25, an open baseline anyone can run."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any

from .. import textmatch as tm
from ..jobcard import JobCard
from .adapter import Adapter
from .grounded import NOT_FOUND, SOURCED_NOT_FOUND, Passage, best_sentence, sentences

LEGAL_SUFFIXES = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "llc",
                  "l", "plc", "lp", "llp", "gmbh", "ag", "sa", "nv", "bv", "sarl", "kg"}


class InMemory(Adapter):
    """Keeps the documents it was given; the base of the reference systems."""

    def __init__(self):
        self.docs: dict[str, dict[str, Any]] = {}

    def reset(self):
        self.docs.clear()

    def upsert(self, documents):
        for d in documents:
            self.docs[d["id"]] = d

    def delete(self, ids):
        for i in ids:
            self.docs.pop(i, None)


# ---------------------------------------------------------------------- null

class NullAdapter(InMemory):
    """Answers nothing: empty lists, empty fields, "not found"."""

    name = "null"

    def info(self):
        return {"name": "null", "vendor": "Full Shift", "version": "1", "mode": "product",
                "settings": {}, "purpose": "harness test"}

    def run(self, request):
        t, i = request["job_type"], request["input"]
        if t == "lookup":
            r: dict[str, Any] = {"passages": []}
        elif t == "extract_fields":
            r = {"fields": {f["name"]: [] for f in i["fields"]}}
        elif t == "compare":
            r = {"cells": {d: {f["name"]: [] for f in i["fields"]} for d in i["documents"]}}
        elif t == "list":
            r = {"documents": []}
        elif t == "sourced_answer":
            r = dict(SOURCED_NOT_FOUND)
        else:
            r = dict(NOT_FOUND)
        return {"job_type": t, "response": r}


# ---------------------------------------------------------------------- oracle

def _expand(text: str, s: int, e: int, min_words: int = 3) -> tuple[int, int]:
    while len(tm.tokens(text[s:e])) < min_words and (s > 0 or e < len(text)):
        s, e = max(0, s - 20), min(len(text), e + 20)
    return s, e


class OracleAdapter(InMemory):
    """Returns the gold answer. Test-only: the runner hands it the job cards
    through bind_gold, which no real system ever receives."""

    name = "oracle"
    wants_gold = True

    def __init__(self):
        super().__init__()
        self.cards: dict[str, JobCard] = {}

    def bind_gold(self, cards_by_run_job_id: dict[str, JobCard]) -> None:
        self.cards = cards_by_run_job_id

    def info(self):
        return {"name": "oracle", "vendor": "Full Shift", "version": "1", "mode": "product",
                "settings": {}, "purpose": "harness test"}

    def _text(self, doc_id: str) -> str:
        d = self.docs.get(doc_id)
        return d["text"] if d else ""

    def run(self, request):
        card = self.cards[request["run_job_id"]]
        t = request["job_type"]
        fn = getattr(self, "_" + card.job_type)
        return {"job_type": t, "response": fn(card)}

    def _lookup(self, card):
        cap = int(card.pass_params.get("max_passage_chars", 3000))
        out = []
        for ev in card.gold["evidence"][:int(card.input.get("k", 10))]:
            if "start" in ev:
                s, e = ev["start"], min(ev["end"], ev["start"] + cap - 1)
                out.append({"doc_id": ev["doc_id"], "text": self._text(ev["doc_id"])[s:e], "start": s, "end": e})
            else:
                out.append({"doc_id": ev["doc_id"], "text": self._text(ev["doc_id"])[:300]})
        return {"passages": out}

    def _values(self, spans, max_items=3):
        return [{"text": sp["text"]} for sp in spans[:max_items]]

    def _extract_fields(self, card):
        return {"fields": {f["name"]: self._values(card.gold["fields"].get(f["name"], []))
                           for f in card.input["fields"]}}

    def _compare(self, card):
        return {"cells": {d: {f["name"]: self._values(card.gold["cells"][d].get(f["name"], []))
                              for f in card.input["fields"]} for d in card.input["documents"]}}

    def _quote(self, doc_id: str, span: dict[str, Any]) -> dict[str, Any]:
        text = self._text(doc_id)
        s, e = _expand(text, span["start"], span["end"])
        return {"doc_id": doc_id, "quote": text[s:e]}

    def _answer(self, card):
        g = card.gold
        if not g.get("answerable"):
            return dict(NOT_FOUND)
        c = self._quote(g["doc_id"], g["spans"][0])
        return {"status": "answered", "text": c["quote"], "citations": [c]}

    def _list(self, card):
        return {"documents": list(card.gold["documents"])}

    def _sourced_answer(self, card):
        g = card.gold
        if not g["answerable"]:
            return dict(SOURCED_NOT_FOUND)
        parts = [v if isinstance(v, str) else v[0] for v in g.get("must_contain", [])]
        parts += [m["id"] for m in g.get("members", [])] + ([str(g["count"])] if "count" in g else [])
        return {"status": "answered", "text": "; ".join(parts), "sources": g["evidence"][:1]}

    def _freshness(self, card):
        g = card.gold
        if card.pass_params.get("rule") == "deleted_never_shown":
            return dict(NOT_FOUND)
        text = self._text(g["doc_id"])
        s = text.find(g["new_clause"])
        s, e = _expand(text, s, s + len(g["new_clause"]))
        return {"status": "answered", "text": text[s:e], "citations": [{"doc_id": g["doc_id"], "quote": text[s:e]}]}


# ---------------------------------------------------------------------- BM25

class BM25Index:
    """Okapi BM25 over passages of about `passage_chars` characters."""

    def __init__(self, k1: float = 1.2, b: float = 0.75, passage_chars: int = 500):
        self.k1, self.b, self.passage_chars = k1, b, passage_chars
        self.passages: dict[int, tuple[str, int, int, int]] = {}      # pid -> doc, start, end, length
        self.postings: dict[str, dict[int, int]] = defaultdict(dict)
        self.doc_pids: dict[str, list[int]] = {}
        self.total = 0
        self._next = 0

    def add(self, doc_id: str, text: str) -> None:
        self.remove(doc_id)
        pids, cur_s, cur_e = [], None, None
        spans = []
        for s, e in sentences(text, self.passage_chars):
            if cur_s is None:
                cur_s, cur_e = s, e
            elif e - cur_s <= self.passage_chars:
                cur_e = e
            else:
                spans.append((cur_s, cur_e))
                cur_s, cur_e = s, e
        if cur_s is not None:
            spans.append((cur_s, cur_e))
        for s, e in spans:
            toks = tm.tokens(text[s:e])
            pid = self._next
            self._next += 1
            self.passages[pid] = (doc_id, s, e, len(toks))
            self.total += len(toks)
            for tok, n in Counter(toks).items():
                self.postings[tok][pid] = n
            pids.append(pid)
        self.doc_pids[doc_id] = pids

    def remove(self, doc_id: str) -> None:
        for pid in self.doc_pids.pop(doc_id, []):
            _, s, e, n = self.passages.pop(pid)
            self.total -= n
        # postings of removed passages are skipped at search time and pruned lazily

    def search(self, query: str, k: int, docs: set[str] | None = None) -> list[tuple[int, float]]:
        n = len(self.passages)
        if not n:
            return []
        avg = self.total / n
        q = [t for t in set(tm.tokens(query)) if t in self.postings]
        frequent = {t for t in q if len(self.postings[t]) > 0.25 * n}
        if len(frequent) < len(q):
            q = [t for t in q if t not in frequent]
        scores: dict[int, float] = defaultdict(float)
        allowed = None if docs is None else {p for d in docs for p in self.doc_pids.get(d, [])}
        for t in q:
            post = self.postings[t]
            df = len(post)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for pid, tf in post.items():
                if pid not in self.passages or (allowed is not None and pid not in allowed):
                    continue
                length = self.passages[pid][3]
                scores[pid] += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * length / avg))
        return sorted(scores.items(), key=lambda x: -x[1])[:k]


def name_key(name: str) -> list[str]:
    toks = tm.tokens(name)
    while toks and toks[-1] in LEGAL_SUFFIXES:
        toks.pop()
    if toks and toks[0] == "the":
        toks = toks[1:]
    return toks


class BM25Adapter(InMemory):
    """Open baseline: BM25 passage search; answers and fields taken word for
    word from the best-matching sentence; lists by exact mention. No language model."""

    name = "bm25"

    def __init__(self, min_f1: float = 0.12):
        super().__init__()
        self.index = BM25Index()
        self.min_f1 = min_f1
        self._norm: dict[str, str] = {}
        self._titles: dict[str, set[str]] = {}
        self._title_post: dict[str, set[str]] = defaultdict(set)

    def info(self):
        return {"name": "bm25", "vendor": "Full Shift", "version": "1", "mode": "product",
                "settings": {"k1": self.index.k1, "b": self.index.b, "passage_chars": self.index.passage_chars,
                             "min_f1": self.min_f1},
                "documentation": "docs/10-harness.md", "stated_indexing_delay_s": 0}

    def reset(self):
        super().reset()
        self.index = BM25Index()
        self._norm.clear()
        self._titles.clear()
        self._title_post.clear()

    def upsert(self, documents):
        super().upsert(documents)
        for d in documents:
            self.index.add(d["id"], d["text"])
            self._norm.pop(d["id"], None)
            self._drop_title(d["id"])
            toks = set(tm.tokens(d.get("title", "")))
            self._titles[d["id"]] = toks
            for tok in toks:
                self._title_post[tok].add(d["id"])

    def delete(self, ids):
        super().delete(ids)
        for i in ids:
            self.index.remove(i)
            self._norm.pop(i, None)
            self._drop_title(i)

    def _drop_title(self, doc_id: str) -> None:
        for tok in self._titles.pop(doc_id, set()):
            self._title_post[tok].discard(doc_id)

    def _passages(self, hits) -> list[Passage]:
        out = []
        for pid, score in hits:
            doc_id, s, e, _ = self.index.passages[pid]
            out.append(Passage(doc_id, self.docs[doc_id]["text"][s:e], self.docs[doc_id].get("title", ""),
                               score, s, e))
        return out

    def _named_doc(self, question: str) -> str | None:
        best, best_score = None, 0.0
        q = set(tm.tokens(question))
        votes: Counter = Counter()
        for tok in q:
            post = self._title_post.get(tok, ())
            if 0 < len(post) <= 2000:
                votes.update(post)
        for doc_id, _ in votes.most_common(50):
            t = self._titles.get(doc_id) or set()
            score = len(q & t) / len(t) if t else 0.0
            if score > best_score:
                best, best_score = doc_id, score
        return best if best_score >= 0.6 else None

    def _norm_text(self, doc_id: str) -> str:
        if doc_id not in self._norm:
            self._norm[doc_id] = " ".join(tm.tokens(self.docs[doc_id]["text"]))
        return self._norm[doc_id]

    def run(self, request):
        t, i = request["job_type"], request["input"]
        if t == "lookup":
            r: dict[str, Any] = {"passages": [p.to_response() for p in
                                              self._passages(self.index.search(i["query"], int(i.get("k", 10))))]}
        elif t == "extract_fields":
            r = {"fields": self._fields(i["document"], i["fields"])}
        elif t == "compare":
            r = {"cells": {d: self._fields(d, i["fields"]) for d in i["documents"]}}
        elif t == "list":
            r = {"documents": self._list(i)}
        else:
            r = self._answer(i["question"], int(i.get("k", 10)))
        return {"job_type": t, "response": r}

    def _fields(self, doc_id: str, fields) -> dict[str, list[dict[str, Any]]]:
        out = {}
        for f in fields:
            probe = f"{f['name']} {f.get('description', '')}"
            ps = self._passages(self.index.search(probe, 3, {doc_id}))
            p, sent, f1 = best_sentence(ps, probe)
            out[f["name"]] = [{"text": sent}] if p and f1 >= self.min_f1 else []
        return out

    def _answer(self, question: str, k: int) -> dict[str, Any]:
        probe = re.sub(r"\s*Quote the clause\.?\s*$", "", question)
        doc = self._named_doc(probe)
        ps = self._passages(self.index.search(probe, min(k, 5), {doc} if doc else None))
        p, sent, f1 = best_sentence(ps, probe)
        if not p or f1 < self.min_f1:
            return dict(NOT_FOUND)
        return {"status": "answered", "text": sent,
                "citations": [{"doc_id": p.doc_id, "quote": sent, "passage": {"doc_id": p.doc_id, "text": p.text}}],
                "passages": [x.to_response() for x in ps]}

    def _list(self, i: dict[str, Any]) -> list[str]:
        k = int(i.get("k", 50))
        needle = i.get("party") or i.get("citation")
        if not needle:
            hits = self.index.search(i["question"], k * 3)
            return list(dict.fromkeys(self.index.passages[p][0] for p, _ in hits))[:k]
        key = name_key(needle) if i.get("party") else tm.tokens(needle)
        if not key:
            return []
        phrase = " " + " ".join(key) + " "
        hits = self.index.search(" ".join(key), 500)
        candidates = dict.fromkeys(self.index.passages[p][0] for p, _ in hits)
        return [d for d in candidates if phrase in " " + self._norm_text(d) + " "][:k]
