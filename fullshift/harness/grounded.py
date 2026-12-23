# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Grounded answering shared by the reference answerer, the extractive
baseline and adapters: numbered passages, prompts that ask for statements with
word-for-word quotes, and the check that keeps only quotes that stand in their
passage. Adapters may use it; nothing here is required by the protocol."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import textmatch as tm

Generate = Callable[[str, list[dict[str, str]], int], str]
"""generate(system_instruction, messages, max_tokens) -> text."""

_SENT_END = re.compile(r"(?<=[.!?;:])\s+(?=\S)")
NOT_FOUND = {"status": "not_found", "text": "Not found in the files.", "citations": []}
SOURCED_NOT_FOUND = {"status": "not_found", "text": "Not found in the files.", "sources": []}
_SAYS_NOT_FOUND = re.compile(
    r"\b(?:nichts|nicht|keine[nrs]?|kein)\b[^.!?\n]{0,80}\b(?:gefunden|finden|vorhanden|hinterlegt|erfasst|verzeichnet"
    r"|dokumentiert|festgehalten|angegeben|bekannt|ersichtlich|vor)\b"
    r"|\b(?:finde|fand|sehe|habe|liegen|liegt|gibt es|es gibt)\b[^.!?\n]{0,40}\b(?:nichts|keine[nrs]?|kein)\b"
    r"|\bkeine (?:informationen|angaben|hinweise|daten|einträge)\b"
    r"|\bnothing (?:was )?found\b|\bfound nothing\b|\bno (?:results?|match(?:es)?|entr(?:y|ies)|such|information|record)\b"
    r"|\b(?:did not|didn't|could not|couldn't|cannot|can't|can not) find\b|\b(?:there (?:is|are)|found|holds?|has|have) no\b"
    r"|\b(?:do not|don't|does not|doesn't) (?:have|hold|contain|say|state|mention)\b"
    r"|\bnot (?:found|recorded|documented|stated|available|known|in the (?:files|graph|brain|passages))\b", re.I)


@dataclass
class Passage:
    doc_id: str
    text: str
    title: str = ""
    score: float | None = None
    start: int | None = None
    end: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_response(self) -> dict[str, Any]:
        p: dict[str, Any] = {"doc_id": self.doc_id, "text": self.text}
        if self.start is not None and self.end is not None:
            p["start"], p["end"] = self.start, self.end
        if self.score is not None:
            p["score"] = float(self.score)
        return p


def says_not_found(text: str) -> bool:
    """Does a free-text answer (German or English) say that nothing was found? For adapters of systems that report
    no status. It reads fixed phrases, so an answer that also denies something counts as "not found": use the status
    only on questions without an answer, as the sourced_answer rule does (docs/06-pass-rules.md 6.9)."""
    return bool(_SAYS_NOT_FOUND.search(tm.normalize(text)))


def sentences(text: str, max_chars: int = 600) -> list[tuple[int, int]]:
    """Sentence-like spans (start, end) of a text; long ones cut at spaces."""
    spans, start = [], 0
    for m in _SENT_END.finditer(text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    out = []
    for s, e in spans:
        while e - s > max_chars:
            cut = text.rfind(" ", s, s + max_chars)
            cut = cut if cut > s else s + max_chars
            out.append((s, cut))
            s = cut + 1
        if text[s:e].strip():
            out.append((s, e))
    return out


def window_around(text: str, start: int, end: int, max_chars: int) -> tuple[int, int]:
    """A span of at most max_chars containing [start, end), cut at spaces."""
    if end - start >= max_chars:
        return start, start + max_chars
    room = (max_chars - (end - start)) // 2
    s, e = max(0, start - room), min(len(text), end + room)
    if s > 0:
        sp = text.find(" ", s, start)
        s = sp + 1 if sp >= 0 else s
    if e < len(text):
        sp = text.rfind(" ", end, e)
        e = sp if sp >= 0 else e
    return s, e


# ---------------------------------------------------------------------- prompts

ANSWER_INSTRUCTION = """You answer questions about a company's files using only the numbered passages you are given.
Write one JSON object per line and nothing else:
- For each statement that answers the question: {"statement": "<the statement>", "source": <passage number>, "quote": "<words copied exactly from that passage that state it>"}
- Quotes are copied word for word, 3 to 60 words, from the one passage named as source.
- Every number in a statement must appear in its quote.
- If the passages do not state the answer, write exactly {"not_found": true} and nothing else.
Never use knowledge from outside the passages."""

FIELDS_INSTRUCTION = """You fill a checklist from a company document using only the numbered passages you are given.
Answer with one JSON object and nothing else: {"<field name>": ["<text copied exactly from a passage>", ...], ...}
- Give every field listed. Copy the words that state the item word for word, at most 3 values per field.
- If the passages do not state an item, give an empty list for it. Never guess."""


SOURCED_INSTRUCTION = """You answer questions about a company using only the numbered passages you are given.
Answer with one JSON object and nothing else: {"answer": "<the complete answer>", "sources": [<numbers of the passages it rests on>]}
- Name every value, name and number the question asks for as the passages write it.
- If the passages do not state the answer, write exactly {"not_found": true}.
Never use knowledge from outside the passages."""


def number_passages(passages: list[Passage]) -> str:
    lines = []
    for i, p in enumerate(passages, 1):
        title = f" ({p.title})" if p.title else ""
        lines.append(f"[{i}]{title}\n{p.text}")
    return "\n\n".join(lines) if lines else "none"


def answer_messages(question: str, passages: list[Passage]) -> list[dict[str, str]]:
    return [{"role": "user", "content":
             f"Numbered passages:\n\n{number_passages(passages)}\n\nQuestion: {question}\n\n"
             "Answer in JSON lines as instructed."}]


def fields_messages(title: str, fields: list[dict[str, Any]], passages: list[Passage]) -> list[dict[str, str]]:
    listing = "\n".join(f"- {f['name']}: {f.get('description', '')}" for f in fields)
    return [{"role": "user", "content":
             f"Document: {title}\n\nNumbered passages:\n\n{number_passages(passages)}\n\nFields:\n{listing}\n\n"
             "Answer with one JSON object as instructed."}]


def fit_passages(passages: list[Passage], budget_bytes: int, keep: int = 3) -> list[Passage]:
    """Cut passages to fit a prompt budget: drop the last ones first, never below `keep`."""
    out, used = [], 0
    for p in passages:
        size = len(p.text.encode()) + 40
        if used + size > budget_bytes and len(out) >= keep:
            break
        out.append(p)
        used += size
    return out


# ---------------------------------------------------------------------- parsing and the check

def _json_objects(text: str) -> list[Any]:
    objs = []
    for line in (text or "").splitlines():
        line = line.strip().strip(",")
        if line.startswith("```") or not line.startswith("{"):
            continue
        try:
            objs.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return objs


def check_answer(text: str, passages: list[Passage], question: str, min_words: int = 3
                 ) -> tuple[dict[str, Any], dict[str, int]]:
    """Turn the model's JSON lines into an answer response, keeping only
    statements whose quote stands in its passage and whose numbers stand in
    the quote. Returns (answer, removed counts by reason)."""
    removed = {"not_a_statement": 0, "unknown_source": 0, "quote_not_found": 0, "number_not_found": 0}
    statements, citations = [], []
    asked = set(tm.numbers(question))
    for obj in _json_objects(text):
        if not isinstance(obj, dict) or obj.get("not_found"):
            continue
        if not isinstance(obj.get("statement"), str) or not isinstance(obj.get("quote"), str):
            removed["not_a_statement"] += 1
            continue
        src = obj.get("source")
        if not isinstance(src, int) or not 1 <= src <= len(passages):
            removed["unknown_source"] += 1
            continue
        p = passages[src - 1]
        quote = obj["quote"].strip().strip('"').strip()
        if len(tm.tokens(quote)) < min_words or not tm.contains(p.text, quote):
            removed["quote_not_found"] += 1
            continue
        quoted = set(tm.numbers(quote))
        if any(n not in quoted and n not in asked for n in tm.numbers(obj["statement"])):
            removed["number_not_found"] += 1
            continue
        statements.append(obj["statement"].strip())
        citations.append({"doc_id": p.doc_id, "quote": quote, "passage": {"doc_id": p.doc_id, "text": p.text}})
    if not citations:
        return dict(NOT_FOUND), removed
    return {"status": "answered", "text": " ".join(statements), "citations": citations}, removed


def read_sourced_answer(text: str, passages: list[Passage]) -> dict[str, Any]:
    """The model's JSON as a sourced_answer response; its sources are the ids of the passages it names. A reply that
    is no JSON is kept as the answer, without sources; its status is read from its words."""
    s, e = (text or "").find("{"), (text or "").rfind("}")
    try:
        data = json.loads(text[s:e + 1]) if 0 <= s < e else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return {"status": "not_found" if says_not_found(text) else "answered", "text": (text or "").strip(), "sources": []}
    if data.get("not_found") or not str(data.get("answer") or "").strip():
        return dict(SOURCED_NOT_FOUND)
    nums = data.get("sources") if isinstance(data.get("sources"), list) else []
    nums = [int(str(n)) for n in nums if re.fullmatch(r"\d{1,4}", str(n))]       # 1 or "1", never true
    ids = [passages[n - 1].doc_id for n in nums if 1 <= n <= len(passages)]
    return {"status": "answered", "text": str(data["answer"]).strip(), "sources": list(dict.fromkeys(ids))}


def check_fields(text: str, fields: list[dict[str, Any]], passages: list[Passage], max_items: int = 3
                 ) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Field values from the model's JSON, keeping only values that stand in a
    passage. Returns (field values, values removed)."""
    data: Any = None
    s, e = (text or "").find("{"), (text or "").rfind("}")
    if s >= 0 and e > s:
        try:
            data = json.loads(text[s:e + 1])
        except json.JSONDecodeError:
            data = None
    out: dict[str, list[dict[str, Any]]] = {}
    removed = 0
    for f in fields:
        values = data.get(f["name"], []) if isinstance(data, dict) else []
        if isinstance(values, str):
            values = [values]
        kept = []
        for v in values if isinstance(values, list) else []:
            if not isinstance(v, str) or not v.strip():
                continue
            src = next((p for p in passages if tm.contains(p.text, v)), None)
            if src is None:
                removed += 1
                continue
            kept.append({"text": v.strip(), "passage": {"doc_id": src.doc_id, "text": src.text}})
        out[f["name"]] = kept[:max_items]
    return out, removed


def best_sentence(passages: list[Passage], probe: str) -> tuple[Passage | None, str, float]:
    """The sentence most like the probe, by token F1 (extractive answering)."""
    best: tuple[Passage | None, str, float] = (None, "", 0.0)
    for p in passages:
        for s, e in sentences(p.text, 400):
            sent = p.text[s:e].strip()
            if len(tm.tokens(sent)) < 3:
                continue
            f1 = tm.token_f1(sent, probe)
            if f1 > best[2]:
                best = (p, sent, f1)
    return best
