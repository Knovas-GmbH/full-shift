# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""A baseline for the Brain set: a language model with Azure AI Search as its only tool.

Search plus a model at question time is how most company knowledge systems answer a list
question. One index holds every corpus contract cut into passages of about 2,000 characters,
semantic ranker on, as a customer would set it up in an afternoon. Per question the model may
call its tool MAX_CALLS times, then answers with contract ids. `ask` takes any tools, so another
system can be measured with the same model, budget and prompt shape.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..ring1.azure_search import AzureSearchAdapter, doc_key

INDEX = "fullshift-brainset"
PASSAGE_CHARS = 2000
OVERLAP_CHARS = 200
TOP = 30
MAX_CALLS = 5
SNIPPET_CHARS = 400

ANSWER_RULES = (
    "Each turn, reply with exactly one line and nothing else: a tool call as shown above, or, when you "
    "are done, ANSWER: [\"<contract id>\", ...]\n"
    f"You may call tools at most {MAX_CALLS} times in total. List every contract that satisfies the question "
    "and no other; use the contract ids exactly as the tools show them. An empty list is a valid answer."
)
AZURE_SYSTEM = (
    "You answer questions about a collection of commercial contracts. You cannot see the contracts; "
    "you have one tool, a search engine over passages of them (Azure AI Search, semantic ranking):\n"
    "SEARCH: <search query>\n" + ANSWER_RULES
)


def passages(text: str) -> list[str]:
    """About PASSAGE_CHARS each, cut at a paragraph or sentence end where there is one, overlapping."""
    out, start, n = [], 0, len(text)
    while start < n:
        end = min(n, start + PASSAGE_CHARS)
        if end < n:
            cut = max(text.rfind("\n", start + PASSAGE_CHARS // 2, end), text.rfind(". ", start + PASSAGE_CHARS // 2, end))
            if cut > start:
                end = cut + 1
        chunk = text[start:end].strip()
        if chunk:
            out.append(chunk)
        if end >= n:
            break
        start = max(end - OVERLAP_CHARS, start + 1)
    return out


def render(hits: list[dict[str, str]]) -> str:
    if not hits:
        return "No results."
    return "\n".join(f"[{h['doc_id']}] {h.get('title', '')}: {' '.join(h['text'].split())}" for h in hits)


class PassageIndex(AzureSearchAdapter):
    """The ring 1 adapter's HTTP and index handling, with passages the model can read."""

    def __init__(self, *a, **kw):
        kw.setdefault("index", INDEX)
        kw["mode"] = "semantic"
        super().__init__(*a, **kw)

    def _create(self) -> None:
        text = {"retrievable": True, "searchable": True, "analyzer": "en.microsoft",
                "filterable": False, "sortable": False, "facetable": False}
        body = {
            "name": self.index,
            "fields": [
                {"name": "key", "type": "Edm.String", "key": True, "filterable": True},
                {"name": "doc_id", "type": "Edm.String", "retrievable": True, "searchable": False,
                 "filterable": True, "sortable": False, "facetable": False},
                {"name": "title", "type": "Edm.String", **text},
                {"name": "content", "type": "Edm.String", **text},
            ],
            "semantic": {"defaultConfiguration": "default", "configurations": [{
                "name": "default",
                "prioritizedFields": {"titleField": {"fieldName": "title"},
                                      "prioritizedContentFields": [{"fieldName": "content"}]},
            }]},
        }
        self._call("PUT", f"/indexes/{self.index}", body, ok=(200, 201, 204))
        self._exists = True

    def upsert(self, documents: list[dict[str, Any]]) -> int:
        if not self._exists:
            self._create()
        rows = [{"@search.action": "mergeOrUpload", "key": doc_key(f"{d['id']}#{i}"), "doc_id": d["id"],
                 "title": d.get("title") or "", "content": p}
                for d in documents for i, p in enumerate(passages(d.get("text") or ""))]
        for i in range(0, len(rows), 200):
            res = self._call("POST", f"/indexes/{self.index}/docs/index", {"value": rows[i:i + 200]}, ok=(200, 207))
            failed = [r for r in (res or {}).get("value", []) if not r.get("status")]
            if failed:
                raise RuntimeError(f"Azure AI Search refused {len(failed)} passages")
        return len(rows)

    def search(self, query: str, top: int = TOP) -> list[dict[str, str]]:
        body = {"search": query, "top": top, "select": "doc_id,title,content", "queryType": "semantic",
                "semanticConfiguration": "default", "captions": "extractive", "count": False}
        hits = []
        for h in (self._call("POST", f"/indexes/{self.index}/docs/search", body) or {}).get("value", []):
            caps = h.get("@search.captions") or []
            text = " ".join(c.get("text", "") for c in caps).strip() or (h.get("content") or "")
            hits.append({"doc_id": h["doc_id"], "title": h.get("title") or "", "text": text[:SNIPPET_CHARS]})
        return hits

    def tools(self) -> dict[str, Callable[[str], str]]:
        return {"SEARCH": lambda q: render(self.search(q))}


def ask(question: str, generate: Callable[[str, list[dict[str, str]], int], str], system: str,
        tools: dict[str, Callable[[str], str]]) -> dict[str, Any]:
    """One question: up to MAX_CALLS tool calls, then the model's list of contract ids.
    Returns contracts, calls, input_tokens (characters sent / 4) and whether it answered."""
    verbs = "|".join(re.escape(v) for v in tools)
    messages = [{"role": "user", "content": f"Question: {question}"}]
    calls, sent = 0, 0
    for _ in range(MAX_CALLS + 2):
        sent += len(system) + sum(len(m["content"]) for m in messages)
        reply = (generate(system, messages, 2000) or "").strip()
        m = re.search(r"ANSWER:\s*(\[.*\])", reply, re.S)
        if m:
            try:
                ids = [str(x) for x in json.loads(m.group(1))]
            except json.JSONDecodeError:
                ids = re.findall(r"\"([^\"]+)\"", m.group(1))
            return {"contracts": ids, "calls": calls, "input_tokens": sent // 4, "answered": True}
        call = re.search(rf"({verbs}):\s*(.+)", reply, re.S)
        messages.append({"role": "assistant", "content": reply or "(no reply)"})
        if call and calls < MAX_CALLS:
            calls += 1
            try:
                result = tools[call.group(1)](call.group(2).strip())
            except Exception as e:              # shown to the model, as a person would see it
                result = f"Tool error: {type(e).__name__}"
            messages.append({"role": "user", "content": "Results:\n" + result})
        else:
            messages.append({"role": "user", "content": "No more tool calls. Reply now with ANSWER: [...]."})
    return {"contracts": [], "calls": calls, "input_tokens": sent // 4, "answered": False}


def answer_all(questions: list[dict[str, Any]], generate, system: str, tools: dict[str, Callable[[str], str]],
               workers: int = 4, max_input_tokens: int | None = None) -> list[dict[str, Any]]:
    """Answers in question order; stops asking new questions past max_input_tokens."""
    spent = {"tokens": 0}

    def one(q):
        if max_input_tokens is not None and spent["tokens"] > max_input_tokens:
            return None
        r = ask(q["text"], generate, system, tools)
        spent["tokens"] += r["input_tokens"]
        return {"id": q["id"], **r}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return [a for a in ex.map(one, questions) if a is not None]
