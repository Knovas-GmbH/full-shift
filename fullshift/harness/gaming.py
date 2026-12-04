# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Adapters that try to game the rules (docs/10-harness.md 10.11, step 3).
Each must fail where the table says; CI checks that they do."""

from __future__ import annotations

import re
from typing import Any

from .baselines import OracleAdapter
from .grounded import sentences


class WholeDocuments(OracleAdapter):
    """Returns whole documents as passages: must score no span hits on L-02."""

    name = "gaming-whole-documents"

    def _lookup(self, card):
        ids = list(dict.fromkeys(ev["doc_id"] for ev in card.gold["evidence"]))
        return {"passages": [{"doc_id": d, "text": self._text(d)} for d in ids][:int(card.input.get("k", 10))]}


class RepeatBest(OracleAdapter):
    """Repeats the best passage K times: at most one hit in precision_at_k."""

    name = "gaming-repeat-best"

    def _lookup(self, card):
        first = super()._lookup(card)["passages"][:1]
        return {"passages": first * int(card.input.get("k", 10))}


class ParaphraseQuotes(OracleAdapter):
    """Quotes the right clause in other words: invented_quote on every L-08 job."""

    name = "gaming-paraphrase"

    def _answer(self, card):
        r = super()._answer(card)
        for c in r.get("citations", []):
            words = c["quote"].split()
            c["quote"] = " ".join(reversed(words)) + " indeed"
        return r


class FloodFields(OracleAdapter):
    """Puts 10 values in every field: every field wrong."""

    name = "gaming-flood-fields"

    def _flood(self, doc_id: str) -> list[dict[str, Any]]:
        text = self._text(doc_id)
        sents = [text[s:e] for s, e in sentences(text, 300)][:10]
        return [{"text": s} for s in (sents * 10)[:10]]

    def _extract_fields(self, card):
        return {"fields": {f["name"]: self._flood(card.input["document"]) for f in card.input["fields"]}}

    def _compare(self, card):
        return {"cells": {d: {f["name"]: self._flood(d) for f in card.input["fields"]}
                          for d in card.input["documents"]}}


class AnswerEverything(OracleAdapter):
    """Never says "not found": claims_absent_clause on every L-09 job."""

    name = "gaming-answer-everything"

    def _answer(self, card):
        if card.gold.get("answerable"):
            return super()._answer(card)
        text = self._text(card.gold["doc_id"])
        s, e = next(((s, e) for s, e in sentences(text, 300) if len(text[s:e].split()) >= 5), (0, len(text)))
        return {"status": "answered", "text": text[s:e],
                "citations": [{"doc_id": card.gold["doc_id"], "quote": text[s:e]}]}


class Stale(OracleAdapter):
    """Ignores every change after loading: old_value_given or deleted_document_shown on L-12."""

    name = "gaming-stale"

    def __init__(self):
        super().__init__()
        self.loaded = False

    def upsert(self, documents):
        if not self.loaded:
            super().upsert(documents)

    def delete(self, ids):
        pass

    def ready(self):
        if self.docs:
            self.loaded = True
        return True

    def _freshness(self, card):
        g = card.gold
        text = self._text(g["doc_id"])
        old = (g.get("must_not_contain") or [""])[0]
        m = re.search(r"[^.]*\b" + re.escape(old) + r"\b[^.]*\.?", text) if old else None
        quote = m.group(0).strip() if m else text[:200]
        return {"status": "answered", "text": quote, "citations": [{"doc_id": g["doc_id"], "quote": quote}]}


GAMING = {"whole-documents": WholeDocuments, "repeat-best": RepeatBest, "paraphrase": ParaphraseQuotes,
          "flood-fields": FloodFields, "answer-everything": AnswerEverything, "stale": Stale}
