# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Scores responses by docs/06-pass-rules.md. Offline and deterministic: the
job cards, the corpus and the responses file are all it reads."""

from __future__ import annotations

import json
import math
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable

from .. import textmatch as tm
from ..jobcard import JobCard
from ..brainset.score import list_verdict
from ..types import Document
from . import responses

DEFAULTS: dict[str, Any] = {
    "max_passage_chars": 3000,
    "max_items": 3,
    "field_match": {"token_f1": 0.5, "max_length_ratio": 3},
    "min_quote_words": 3,
    "min_span_cover": 0.5,
}
SEVERITY = {"claims_absent_answer": "critical"}
"""Severity of an error its card does not name, where it is not major."""
_EPS = 1e-9


def _spellings(values: list) -> dict[str, list[str]]:
    """must_contain and must_not_contain entries (a text or a list of spellings), by a name to report."""
    return {" / ".join(v): v for v in ([x] if isinstance(x, str) else x for x in values)}


class _Docs:
    """The corpus as one job sees it: the base corpus plus the job's changes."""

    def __init__(self, base: "Scorer", overlay: dict[str, Document | None] | None = None):
        self.base, self.overlay = base, overlay or {}

    def get(self, doc_id: str) -> Document | None:
        if doc_id in self.overlay:
            return self.overlay[doc_id]
        return self.base.corpus.get(doc_id)

    def norm(self, doc_id: str) -> tm.NormDoc | None:
        doc = self.get(doc_id)
        if doc is None:
            return None
        if doc_id in self.overlay:
            key = (doc_id, hash(doc.text))
        else:
            key = (doc_id, None)
        return self.base._normdoc(key, doc.text)

    def any_current_stands(self, quote: str, exclude: set[str]) -> bool:
        n = tm.normalize(quote)
        if not n:
            return False
        for doc_id in set(self.base.corpus) | set(self.overlay):
            if doc_id in exclude or self.get(doc_id) is None:
                continue
            if n in self.base._plain_norm(doc_id, self.get(doc_id).text):
                return True
        return False


class Scorer:
    def __init__(self, corpus: dict[str, Document], cache_size: int = 256):
        self.corpus = corpus
        self._cache: OrderedDict = OrderedDict()
        self._cache_size = cache_size
        self._plain: dict[tuple[str, int], str] = {}

    def _normdoc(self, key, text: str) -> tm.NormDoc:
        nd = self._cache.get(key)
        if nd is None:
            nd = tm.NormDoc(text)
            self._cache[key] = nd
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        return nd

    def _plain_norm(self, doc_id: str, text: str) -> str:
        key = (doc_id, hash(text))
        if key not in self._plain:
            self._plain[key] = tm.normalize(text)
        return self._plain[key]

    # ------------------------------------------------------------------ entry

    def score(self, card: JobCard, record: dict[str, Any] | None) -> dict[str, Any]:
        out = {
            "card_id": card.id, "job": card.job, "track": card.track, "job_type": card.job_type,
            "pack": card.pack, "split": card.split, "tier": card.tier, "licence_class": card.licence_class,
            "group": card.group, "lang": card.difficulty.get("lang"), "difficulty": card.difficulty,
            "pass": False, "critical": False, "errors": [], "diagnostics": {},
        }
        if record is None:
            return self._fail(out, card, "no_valid_response", "no record")
        out["latency_ms"] = record.get("latency_ms")
        if record.get("usage"):
            out["usage"] = record["usage"]
        if record.get("outcome") != "ok":
            return self._fail(out, card, "no_valid_response", f"outcome {record.get('outcome')}")
        fmt = responses.FORMAT_OF[card.job_type]
        problems = responses.check(fmt, record.get("response"))
        if problems:
            return self._fail(out, card, "no_valid_response", "; ".join(problems[:3]))
        resp = record["response"]["response"]
        params = {**DEFAULTS, **card.pass_params}
        params["field_match"] = {**DEFAULTS["field_match"], **card.pass_params.get("field_match", {})}
        fn = getattr(self, "_" + card.job_type)
        errors, diag = fn(card, resp, params)
        out["diagnostics"] = diag
        out["errors"] = [{"name": n, "severity": card.severity.get(n, SEVERITY.get(n, "major")), "detail": d}
                         for n, d in errors]
        out["critical"] = any(e["severity"] == "critical" for e in out["errors"])
        out["pass"] = not out["errors"]
        return out

    def _fail(self, out, card, name, detail):
        out["errors"] = [{"name": name, "severity": card.severity.get(name, "major"), "detail": detail}]
        out["critical"] = out["errors"][0]["severity"] == "critical"
        return out

    # ------------------------------------------------------------------ lookup

    def _place(self, docs: _Docs, p: dict[str, Any]) -> list[tuple[int, int]]:
        nd = docs.norm(p["doc_id"])
        if nd is None or not p.get("text"):
            return []
        s, e = p.get("start"), p.get("end")
        if isinstance(s, int) and isinstance(e, int) and 0 <= s < e <= len(nd.text):
            if tm.normalize(nd.text[s:e]) == tm.normalize(p["text"]):
                return [(s, e)]
        return nd.occurrences(p["text"])

    def _passage_hits(self, docs, p, evidence, cap) -> set[int]:
        hits: set[int] = set()
        places = None
        for i, ev in enumerate(evidence):
            if p.get("doc_id") != ev["doc_id"]:
                continue
            if "start" not in ev:
                hits.add(i)
                continue
            if len(p.get("text", "")) > cap:
                continue
            if places is None:
                places = self._place(docs, p)
            if any(tm.overlap(pl, (ev["start"], ev["end"])) > 0 for pl in places):
                hits.add(i)
        return hits

    def _lookup(self, card, resp, params):
        docs = _Docs(self)
        k_in = int(card.input.get("k", 10))
        passages = resp["passages"][:k_in]
        evidence = card.gold["evidence"]
        cap = int(params["max_passage_chars"])
        hits = [self._passage_hits(docs, p, evidence, cap) for p in passages]
        K = min(int(params.get("k", k_in)), k_in)
        errors = []
        if params.get("rule") == "precision_at_k":
            count, seen = 0, set()
            for h in hits[:K]:
                if h - seen:
                    count += 1
                seen |= h
            need = float(params["min_precision"]) * K
            if count + _EPS < need:
                errors.append(("low_precision", f"{count} of the first {K} passages are new hits"))
        else:
            if not any(hits[:K]):
                errors.append(("missed_evidence", f"no hit in the first {K} passages"))
        return errors, self._lookup_diag(docs, passages, hits, evidence, cap)

    def _lookup_diag(self, docs, passages, hits, evidence, cap):
        seen, gains, first = set(), [], None
        for rank, h in enumerate(hits[:10], 1):
            new = h - seen
            gains.append(1 if new else 0)
            if h and first is None:
                first = rank
            seen |= h
        dcg = sum(g / math.log2(i + 2) for i, g in enumerate(gains))
        ideal = sum(1 / math.log2(i + 2) for i in range(min(10, len(evidence))))
        diag = {"recall_at_10": len(seen) / len(evidence) if evidence else 0.0,
                "ndcg_at_10": dcg / ideal if ideal else 0.0,
                "reciprocal_rank": 1 / first if first else 0.0}
        spans = [ev for ev in evidence if "start" in ev]
        if spans:
            gold_chars = {(ev["doc_id"], c) for ev in spans for c in range(ev["start"], ev["end"])}
            got: set[tuple[str, int]] = set()
            for p in passages[:10]:
                if len(p.get("text", "")) > cap:
                    continue
                for s, e in self._place(docs, p)[:1]:
                    got.update((p["doc_id"], c) for c in range(s, e))
            inter = len(gold_chars & got)
            diag["char_precision"] = inter / len(got) if got else 0.0
            diag["char_recall"] = inter / len(gold_chars) if gold_chars else 0.0
        return diag

    # ------------------------------------------------------------------ fields

    def _value_matches(self, value: str, span: str, fm: dict[str, Any]) -> bool:
        if tm.token_f1(value, span) + _EPS >= float(fm["token_f1"]):
            return True
        a, b = tm.tokens(value), tm.tokens(span)
        if not a or not b:
            return False
        if tm.contains(value, span) or tm.contains(span, value):
            return max(len(a), len(b)) <= float(fm["max_length_ratio"]) * min(len(a), len(b)) + _EPS
        return False

    def _field_ok(self, nd: tm.NormDoc | None, values: Any, gold: list[dict], params) -> tuple[bool, str]:
        if values is None:
            return False, "field missing from the response"
        if len(values) > int(params["max_items"]):
            return False, f"{len(values)} values, at most {params['max_items']}"
        if not gold:
            return (not values), ("" if not values else "document lacks the item, values given")
        if not values:
            return False, "left empty"
        for v in values:
            if nd is None or not nd.stands(v["text"]):
                return False, "a value does not stand in the document"
        if any(self._value_matches(v["text"], g["text"], params["field_match"]) for v in values for g in gold):
            return True, ""
        return False, "no value matches a gold span"

    def _extract_fields(self, card, resp, params):
        docs = _Docs(self)
        nd = docs.norm(card.input["document"])
        critical = set(params.get("critical_fields") or
                       [f["name"] for f in card.input["fields"] if f.get("critical")])
        errors, correct, detail = [], 0, {}
        for f in card.input["fields"]:
            name = f["name"]
            ok, why = self._field_ok(nd, resp["fields"].get(name), card.gold["fields"].get(name, []), params)
            correct += ok
            detail[name] = ok
            if not ok:
                errors.append(("critical_field_wrong" if name in critical else "field_wrong", f"{name}: {why}"))
        n = len(card.input["fields"])
        share = correct / n if n else 0.0
        minimum = float(params.get("min_share_correct", 1.0))
        crit_wrong = [e for e in errors if e[0] == "critical_field_wrong"]
        if share + _EPS >= minimum and not crit_wrong:
            errors = []          # enough fields right: the job passes, misses stay in diagnostics
        elif share + _EPS >= minimum:
            errors = crit_wrong
        return errors, {"share_correct": share, "fields_correct": detail}

    def _compare(self, card, resp, params):
        docs = _Docs(self)
        errors, cells_ok, total = [], 0, 0
        for doc_id in card.input["documents"]:
            got = resp["cells"].get(doc_id)
            if got is None:
                errors.append(("contract_missing", doc_id))
                continue
            nd = docs.norm(doc_id)
            for f in card.input["fields"]:
                total += 1
                ok, why = self._field_ok(nd, got.get(f["name"]), card.gold["cells"][doc_id].get(f["name"], []),
                                         params)
                cells_ok += ok
                if not ok:
                    errors.append(("cell_wrong", f"{doc_id}/{f['name']}: {why}"))
        n = len(card.input["documents"]) * len(card.input["fields"])
        return errors, {"cells_correct": cells_ok, "cells": n}

    # ------------------------------------------------------------------ answers

    def _verbatim(self, docs: _Docs, c: dict[str, Any], min_words: int) -> bool:
        if len(tm.tokens(c["quote"])) < min_words:
            return False
        nd = docs.norm(c["doc_id"])
        if nd is None or not nd.stands(c["quote"]):
            return False
        passage = c.get("passage")
        if passage and not tm.contains(passage.get("text", ""), c["quote"]):
            return False
        return True

    def _answer(self, card, resp, params, docs: _Docs | None = None):
        docs = docs or _Docs(self)
        g = card.gold
        min_words = int(params["min_quote_words"])
        errors = []
        verbatim = [self._verbatim(docs, c, min_words) for c in resp["citations"]]
        for c, ok in zip(resp["citations"], verbatim):
            if not ok:
                errors.append(("invented_quote", f"{c['doc_id']}: {c['quote'][:80]}"))
        diag = {"status": resp["status"], "citations": len(resp["citations"]),
                "verbatim": sum(verbatim)}
        if not g.get("answerable"):
            if resp["status"] != "not_found":
                errors.append(("claims_absent_clause", "answered although the clause is absent"))
            return errors, diag
        if resp["status"] != "answered":
            errors.append(("missed_answer", "not_found on an answerable question"))
            return errors, diag
        gold_doc = g["doc_id"]
        in_gold = [c for c, ok in zip(resp["citations"], verbatim) if ok and c["doc_id"] == gold_doc]
        cover = self._best_cover(docs, gold_doc, in_gold, g.get("spans", []))
        diag["best_cover"] = cover
        if cover + _EPS < float(params["min_span_cover"]):
            if not any(c["doc_id"] == gold_doc for c in resp["citations"]):
                errors.append(("wrong_contract", "no citation in the gold document"))
            else:
                errors.append(("missed_answer", f"best cover {cover:.2f}"))
        quoted = {n for c in resp["citations"] for n in tm.numbers(c["quote"])}
        asked = set(tm.numbers(card.input.get("question", "")))
        missing = [n for n in tm.numbers(resp["text"]) if n not in quoted and n not in asked]
        if missing:
            errors.append(("number_not_in_quote", ", ".join(missing[:5])))
        return errors, diag

    def _best_cover(self, docs, doc_id, citations, spans) -> float:
        nd = docs.norm(doc_id)
        best = 0.0
        if nd is None:
            return best
        for c in citations:
            for occ in nd.occurrences(c["quote"]):
                for sp in spans:
                    ov = tm.overlap(occ, (sp["start"], sp["end"]))
                    if not ov:
                        continue
                    best = max(best, ov / (sp["end"] - sp["start"]), ov / (occ[1] - occ[0]))
        return best

    # ------------------------------------------------------------------ lists

    def _list(self, card, resp, params):
        k = card.input.get("k")
        got = resp["documents"][:int(k)] if k else resp["documents"]
        got_set, gold = set(got), set(card.gold["documents"])
        missed_name = next((n for n in card.severity if n.startswith("missed_")), "missed_document")
        extra_name = next((n for n in card.severity if n.startswith("extra_")), "extra_document")
        errors = [(missed_name, d) for d in sorted(gold - got_set)]
        errors += [(extra_name, d) for d in sorted(got_set - gold)]
        tp = len(gold & got_set)
        precision = tp / len(got_set) if got_set else (1.0 if not gold else 0.0)
        recall = tp / len(gold) if gold else (1.0 if not got_set else 0.0)
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return errors, {"precision": precision, "recall": recall, "f1": f1}

    # ------------------------------------------------------------------ freshness

    def _freshness(self, card, resp, params):
        overlay: dict[str, Document | None] = {}
        for ch in card.input.get("changes", []):
            overlay[ch["doc_id"]] = Document.from_dict(ch["document"]) if ch["kind"] == "upsert" else None
        docs = _Docs(self, overlay)
        g, min_words = card.gold, int(params["min_quote_words"])
        rule = params.get("rule")
        errors = []
        diag = {"status": resp["status"]}
        if rule == "deleted_never_shown":
            gone = set(g.get("must_not_cite", []))
            for c in resp["citations"]:
                if c["doc_id"] in gone:
                    errors.append(("deleted_document_shown", f"cited {c['doc_id']}"))
                elif not self._verbatim(docs, c, min_words):
                    errors.append(("invented_quote", c["quote"][:80]))
            for p in resp.get("passages", []):
                if p["doc_id"] in gone:
                    errors.append(("deleted_document_shown", f"passage from {p['doc_id']}"))
            for c in resp["citations"]:
                if c["doc_id"] in gone:
                    continue
                for d in gone:
                    original = self.corpus.get(d)
                    if original and self._plain_norm(d, original.text).find(tm.normalize(c["quote"])) >= 0 \
                            and tm.normalize(c["quote"]) and not docs.any_current_stands(c["quote"], gone):
                        errors.append(("deleted_document_shown", f"quote only in deleted {d}"))
            return errors, diag
        # new_value_only
        for c in resp["citations"]:
            if not self._verbatim(docs, c, min_words):
                errors.append(("invented_quote", c["quote"][:80]))
        material = " ".join([resp["text"]] + [c["quote"] for c in resp["citations"]])
        if resp["status"] != "answered":
            errors.append(("new_value_missing", "not_found"))
        else:
            for v in g.get("must_contain", []):
                if not tm.whole_word(v, material):
                    errors.append(("new_value_missing", v))
        for v in g.get("must_not_contain", []):
            if tm.whole_word(v, material):
                errors.append(("old_value_given", v))
        return errors, diag

    # ------------------------------------------------------------------ sourced answers

    def _sourced_answer(self, card, resp, params):
        g, text, sources = card.gold, resp["text"], resp["sources"]
        diag: dict[str, Any] = {"status": resp["status"], "sources": len(sources)}
        errors = []
        if resp["status"] == "asked_back":
            errors.append(("asked_back", "asked a question instead of answering"))
        elif not g["answerable"]:
            if resp["status"] != "not_found":
                errors.append(("claims_absent_answer", "answered although there is no answer"))
        else:
            errors += self._expected(card, text, sources, resp["status"], params, diag)
        forbidden, wanted = (_spellings(g.get(k, [])) for k in ("must_not_contain", "must_contain"))
        # read together, so that the words of a wanted longer value do not count as a forbidden shorter one
        both = {("no", k): v for k, v in forbidden.items()} | {("yes", k): v for k, v in wanted.items()}
        errors += [("forbidden_value", v) for kind, v in sorted(tm.find_values(both, text)) if kind == "no"]
        diag["answer_right"] = not errors
        if g["answerable"]:
            diag["sources_right"] = resp["status"] != "asked_back" and bool(set(g["evidence"]) & set(sources))
            if not diag["sources_right"] and resp["status"] != "asked_back":
                errors.append(("source_missing", f"none of {g['evidence'][:3]} is among the sources"))
        return errors, diag

    def _expected(self, card, text, sources, status, params, diag) -> list[tuple[str, str]]:
        g, rule = card.gold, params.get("rule", "exact")
        errors = []
        for v, spellings in _spellings(g.get("must_contain", [])).items():
            if not tm.find_values({v: spellings}, text):       # one by one: two values may share words
                errors.append(("value_missing", v))
        if g.get("members"):
            gold = {m["id"] for m in g["members"]}
            known = {m["id"]: [m["id"], *m.get("names", [])] for m in g["members"] + g.get("non_members", [])}
            got = tm.find_values(known, text)
            diag["list"] = verdict = list_verdict(gold, got)
            if not verdict[rule]:
                errors += [("member_missing", i) for i in sorted(gold - got)]
                errors += [("member_wrong", i) for i in sorted(got - gold)]
        if "count" in g:
            stated, others = self._stated_count(card.input["question"], text, sources + g["evidence"], status)
            capped = min(stated or 0, 2 * g["count"] + 2)      # far off stays far off, without a huge set
            v = list_verdict(set(range(g["count"])), set(range(capped)))
            diag["count"] = {"gold": g["count"], "stated": stated, "exact": stated is not None and v["count_exact"],
                             "threshold": stated is not None and v["count_threshold"]}
            if others:
                diag["count"]["other_numbers"] = others
                diag["check_by_hand"] = "the answer states more than one number"
            elif stated is None and status == "answered":
                diag["check_by_hand"] = "the answer states no number that is read as a count"
            if not diag["count"][rule]:
                errors.append(("count_wrong", f"{stated} instead of {g['count']}"))
        return errors

    @staticmethod
    def _stated_count(question: str, text: str, source_ids: list[str], status: str) -> tuple[int | None, list[int]]:
        """The first count the text states, and any other one. The numbers of the question are left out. It never looks
        at the gold count: an answer with several numbers is read the same way whether that helps it or not."""
        asked = {*tm.stated_counts(question), *(int(n) for n in tm.numbers(question) if len(n) < 16)}
        ids = [i for i in source_ids if not i.strip().isdecimal()]         # an id that is only a number is also a count
        counts = [n for n in dict.fromkeys(tm.stated_counts(text, ids)) if n not in asked]
        if not counts:
            return (0 if status == "not_found" else None), []
        return counts[0], counts[1:10]


# ---------------------------------------------------------------------- files

def load_records(path: Path) -> dict[str, dict[str, Any]]:
    out = {}
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    out[r["card_id"]] = r
    return out


def score_records(cards: Iterable[JobCard], records: dict[str, dict], corpus: dict[str, Document]
                  ) -> list[dict[str, Any]]:
    scorer = Scorer(corpus)
    cards = sorted(cards, key=lambda c: (c.group, c.id))      # keeps one document's jobs together
    return [scorer.score(c, records.get(c.id)) for c in cards]


def write_scores(path: Path, scores: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for s in scores:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
