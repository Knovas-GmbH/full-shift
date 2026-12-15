# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Checks that built jobs are sound: cards complete, every gold document present
in the corpus, every gold span matching the document text character for
character."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .jobcard import JobCard, read_jobs
from .types import Document


def _span_ok(doc: Document | None, span: dict[str, Any]) -> str | None:
    if doc is None:
        return "document not in corpus"
    if "start" in span and "end" in span:
        s, e = int(span["start"]), int(span["end"])
        if not 0 <= s < e <= len(doc.text):
            return f"span {s}-{e} outside document of length {len(doc.text)}"
        if "text" in span and doc.text[s:e] != span["text"]:
            return f"span {s}-{e} text differs from document"
    return None


def check_card(card: JobCard, corpus: dict[str, Document]) -> list[str]:
    errors = list(card.validate())
    g, i = card.gold, card.input

    def need(doc_id: str, what: str) -> None:
        if doc_id not in corpus:
            errors.append(f"{what}: document {doc_id} not in corpus")

    if card.job_type == "lookup":
        for ev in g.get("evidence", []):
            err = _span_ok(corpus.get(ev["doc_id"]), ev)
            if err:
                errors.append(f"evidence {ev['doc_id']}: {err}")
        if not g.get("evidence"):
            errors.append("lookup job without evidence")
    elif card.job_type == "extract_fields":
        need(i["document"], "input.document")
        for name, spans in g.get("fields", {}).items():
            for s in spans:
                err = _span_ok(corpus.get(i["document"]), s)
                if err:
                    errors.append(f"field {name}: {err}")
    elif card.job_type == "compare":
        for doc_id in i["documents"]:
            need(doc_id, "input.documents")
        for doc_id, cells in g.get("cells", {}).items():
            for name, spans in cells.items():
                for s in spans:
                    err = _span_ok(corpus.get(doc_id), s)
                    if err:
                        errors.append(f"cell {doc_id}/{name}: {err}")
    elif card.job_type == "answer":
        if g.get("doc_id"):
            need(g["doc_id"], "gold.doc_id")
        for s in g.get("spans", []):
            err = _span_ok(corpus.get(g.get("doc_id", "")), s)
            if err:
                errors.append(f"answer span: {err}")
        if g.get("answerable") and not g.get("spans"):
            errors.append("answerable job without gold spans")
    elif card.job_type == "list":
        for doc_id in g.get("documents", []):
            need(doc_id, "gold.documents")
    elif card.job_type == "freshness":
        for ch in i.get("changes", []):
            need(ch["doc_id"], "input.changes")
            if ch["kind"] == "upsert" and ch.get("document", {}).get("id") != ch["doc_id"]:
                errors.append("upsert change: document id differs from doc_id")
    return errors


def check_corpus(docs: list[Document]) -> list[str]:
    """Ids and paths must be unique and paths present: harnesses map the file
    paths a system reports back to document ids (docs/10-harness.md)."""
    problems, ids, paths = [], set(), set()
    for d in docs:
        if d.id in ids:
            problems.append(f"corpus: duplicate document id {d.id}")
        ids.add(d.id)
        if not d.path:
            problems.append(f"corpus: document {d.id} has no path")
        elif d.path in paths:
            problems.append(f"corpus: duplicate path {d.path} ({d.id})")
        paths.add(d.path)
    return problems


def validate_dir(built: Path, sealed: Path | None = None) -> tuple[int, list[str]]:
    from .corpus import read_corpus
    docs = list(read_corpus(built / "corpus.jsonl"))
    corpus = {d.id: d for d in docs}
    files = sorted((built / "jobs").glob("*.jsonl"))
    if sealed and (sealed / "jobs.jsonl").exists():
        files.append(sealed / "jobs.jsonl")
    n, problems = 0, check_corpus(docs)
    for f in files:
        for card in read_jobs(f):
            n += 1
            for e in check_card(card, corpus):
                problems.append(f"{card.id}: {e}")
    return n, problems
