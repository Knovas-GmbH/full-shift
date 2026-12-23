# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Component mode (docs/10-harness.md 10.5): the system under test only
retrieves; one reference answerer, the same for every system, turns its
passages into answers, field values, cells and lists."""

from __future__ import annotations

import json
import re
from typing import Any

from .adapter import Adapter
from .grounded import (ANSWER_INSTRUCTION, FIELDS_INSTRUCTION, NOT_FOUND, SOURCED_INSTRUCTION, Generate, Passage,
                       check_answer, check_fields, answer_messages, fields_messages, fit_passages, number_passages,
                       read_sourced_answer)

LIST_INSTRUCTION = """You decide which numbered passages satisfy a request about a company's files, using only the passages.
Answer with one JSON object and nothing else: {"sources": [<passage numbers that satisfy the request>]}.
Give an empty list if none does."""


class ComponentSystem:
    """Wraps a retrieval adapter with the reference answerer."""

    def __init__(self, adapter: Adapter, generate: Generate, prompt_bytes: int = 24000, max_tokens: int = 1536):
        self.adapter, self.generate = adapter, generate
        self.prompt_bytes, self.max_tokens = prompt_bytes, max_tokens

    def info(self) -> dict[str, Any]:
        return {"answerer": {"model": getattr(self.generate, "model", "unknown"), "prompt_bytes": self.prompt_bytes,
                             "max_tokens": self.max_tokens}}

    def _retrieve(self, rid: str, query: str, k: int) -> list[Passage]:
        r = self.adapter.run({"run_job_id": rid, "job_type": "lookup", "input": {"query": query, "k": k}})
        return [Passage(p["doc_id"], p["text"], score=p.get("score")) for p in r["response"]["passages"]]

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        t, i, rid = request["job_type"], request["input"], request["run_job_id"]
        if t == "lookup":
            return self.adapter.run(request)
        if t == "answer":
            ps = fit_passages(self._retrieve(rid, i["question"], int(i.get("k", 10))), self.prompt_bytes)
            text = self.generate(ANSWER_INSTRUCTION, answer_messages(i["question"], ps), self.max_tokens)
            ans, removed = check_answer(text, ps, i["question"])
            ans["passages"] = [p.to_response() for p in ps]
            return {"job_type": t, "response": ans, "trace": {"removed": removed}}
        if t == "sourced_answer":
            ps = fit_passages(self._retrieve(rid, i["question"], int(i.get("k", 10))), self.prompt_bytes)
            text = self.generate(SOURCED_INSTRUCTION, [{"role": "user", "content":
                                 f"Numbered passages:\n\n{number_passages(ps)}\n\nQuestion: {i['question']}"}],
                                 self.max_tokens)
            return {"job_type": t, "response": read_sourced_answer(text, ps),
                    "trace": {"passages": [p.doc_id for p in ps]}}
        if t == "extract_fields":
            title = i.get("document_title", "")
            return {"job_type": t, "response": {"fields": self._fields(rid, i["document"], title, i["fields"])}}
        if t == "compare":
            titles = i.get("document_titles", {})
            return {"job_type": t, "response": {"cells": {
                d: self._fields(rid, d, titles.get(d, ""), i["fields"]) for d in i["documents"]}}}
        if t == "list":
            return {"job_type": t, "response": {"documents": self._list(rid, i)}}
        return {"job_type": t, "response": dict(NOT_FOUND)}

    def _fields(self, rid, doc_id, title, fields):
        pool: dict[str, Passage] = {}
        for f in fields:
            for p in self._retrieve(rid, f"{title} {f['name']} {f.get('description', '')}", 10):
                if p.doc_id == doc_id:
                    pool.setdefault(p.text, p)
        ps = fit_passages(list(pool.values()), self.prompt_bytes)
        text = self.generate(FIELDS_INSTRUCTION, fields_messages(title, fields, ps), self.max_tokens)
        values, _ = check_fields(text, fields, ps)
        return values

    def _list(self, rid, i):
        query = " ".join(x for x in (i.get("party"), i.get("citation"), i["question"]) if x)
        ps = fit_passages(self._retrieve(rid, query, int(i.get("k", 50))), self.prompt_bytes)
        text = self.generate(LIST_INSTRUCTION, [{"role": "user", "content":
                             f"Numbered passages:\n\n{number_passages(ps)}\n\nRequest: {i['question']}"}],
                             self.max_tokens)
        m = re.search(r"\{.*\}", text or "", re.S)
        try:
            nums = json.loads(m.group(0)).get("sources", []) if m else []
        except json.JSONDecodeError:
            nums = []
        docs = [ps[n - 1].doc_id for n in nums if isinstance(n, int) and 1 <= n <= len(ps)]
        return list(dict.fromkeys(docs))
