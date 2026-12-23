# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Checks a response against docs/response.schema.json without dependencies."""

from __future__ import annotations

from typing import Any

FORMAT_OF = {"lookup": "lookup", "extract_fields": "extract_fields", "compare": "compare",
             "answer": "answer", "list": "list", "freshness": "answer",
             "sourced_answer": "sourced_answer"}
"""The response format each job type answers in (freshness jobs are asked as answer jobs)."""

_PASSAGE_KEYS = {"doc_id", "text", "start", "end", "score", "source_ref"}


def _passage(p: Any, where: str) -> list[str]:
    if not isinstance(p, dict):
        return [f"{where}: not an object"]
    errs = []
    if not isinstance(p.get("doc_id"), str):
        errs.append(f"{where}.doc_id: missing or not a string")
    if not isinstance(p.get("text"), str):
        errs.append(f"{where}.text: missing or not a string")
    for k in ("start", "end"):
        if k in p and (not isinstance(p[k], int) or isinstance(p[k], bool) or p[k] < 0):
            errs.append(f"{where}.{k}: not a non-negative integer")
    if "score" in p and not isinstance(p["score"], (int, float)):
        errs.append(f"{where}.score: not a number")
    if "source_ref" in p and not isinstance(p["source_ref"], str):
        errs.append(f"{where}.source_ref: not a string")
    extra = set(p) - _PASSAGE_KEYS
    if extra:
        errs.append(f"{where}: unknown keys {sorted(extra)}")
    return errs


def _items(values: Any, where: str) -> list[str]:
    if not isinstance(values, list):
        return [f"{where}: not a list"]
    errs = []
    for i, it in enumerate(values):
        if not isinstance(it, dict) or not isinstance(it.get("text"), str):
            errs.append(f"{where}[{i}]: needs a text")
            continue
        if set(it) - {"text", "passage"}:
            errs.append(f"{where}[{i}]: unknown keys")
        if "passage" in it:
            errs += _passage(it["passage"], f"{where}[{i}].passage")
    return errs


def _field_values(fv: Any, where: str) -> list[str]:
    if not isinstance(fv, dict):
        return [f"{where}: not an object"]
    errs = []
    for name, values in fv.items():
        errs += _items(values, f"{where}.{name}")
    return errs


def _citations(cs: Any, where: str) -> list[str]:
    if not isinstance(cs, list):
        return [f"{where}: not a list"]
    errs = []
    for i, c in enumerate(cs):
        w = f"{where}[{i}]"
        if not isinstance(c, dict):
            errs.append(f"{w}: not an object")
            continue
        if not isinstance(c.get("doc_id"), str) or not isinstance(c.get("quote"), str):
            errs.append(f"{w}: needs doc_id and quote")
        if set(c) - {"doc_id", "quote", "passage"}:
            errs.append(f"{w}: unknown keys")
        if "passage" in c:
            errs += _passage(c["passage"], f"{w}.passage")
    return errs


def check(fmt: str, obj: Any) -> list[str]:
    """Problems of a response object (the adapter's whole answer) for a format."""
    if not isinstance(obj, dict):
        return ["response is not an object"]
    if obj.get("job_type") != fmt:
        return [f"job_type is {obj.get('job_type')!r}, expected {fmt!r}"]
    r = obj.get("response")
    if not isinstance(r, dict):
        return ["response.response is not an object"]
    if fmt == "lookup":
        if not isinstance(r.get("passages"), list):
            return ["passages: missing"]
        return [e for i, p in enumerate(r["passages"]) for e in _passage(p, f"passages[{i}]")]
    if fmt == "extract_fields":
        if "fields" not in r:
            return ["fields: missing"]
        return _field_values(r["fields"], "fields")
    if fmt == "compare":
        cells = r.get("cells")
        if not isinstance(cells, dict):
            return ["cells: missing"]
        return [e for d, fv in cells.items() for e in _field_values(fv, f"cells.{d}")]
    if fmt == "answer":
        errs = []
        if r.get("status") not in ("answered", "not_found"):
            errs.append("status: must be answered or not_found")
        if not isinstance(r.get("text"), str):
            errs.append("text: missing")
        errs += _citations(r.get("citations"), "citations")
        if "passages" in r:
            if not isinstance(r["passages"], list):
                errs.append("passages: not a list")
            else:
                errs += [e for i, p in enumerate(r["passages"]) for e in _passage(p, f"passages[{i}]")]
        if set(r) - {"status", "text", "citations", "passages"}:
            errs.append("unknown keys in answer")
        return errs
    if fmt == "list":
        docs = r.get("documents")
        if not isinstance(docs, list) or not all(isinstance(d, str) for d in docs):
            return ["documents: must be a list of ids"]
        if len(set(docs)) != len(docs):
            return ["documents: repeated ids"]
        if "citations" in r:
            return _citations(r["citations"], "citations")
        return []
    if fmt == "sourced_answer":
        errs = []
        if r.get("status") not in ("answered", "not_found", "asked_back"):
            errs.append("status: must be answered, not_found or asked_back")
        if not isinstance(r.get("text"), str):
            errs.append("text: missing")
        if not isinstance(r.get("sources"), list) or not all(isinstance(s, str) for s in r["sources"]):
            errs.append("sources: must be a list of ids")
        if set(r) - {"status", "text", "sources"}:
            errs.append("unknown keys in sourced_answer")
        return errs
    return [f"unknown format {fmt}"]
