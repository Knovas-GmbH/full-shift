# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Scoring of the Brain set: each list exact and on a threshold, its count, and per contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

MIN_RECALL = 0.9
COUNT_TOLERANCE = 0.1
RULES = {"list_exact": "listed set equals the labelled set",
         "list_threshold": f"at least {int(MIN_RECALL * 100)} % of the labelled contracts listed, none wrongly",
         "count_exact": "number equals the labelled number",
         "count_threshold": f"number within {int(COUNT_TOLERANCE * 100)} % of the labelled number"}


def list_verdict(gold: set[str], got: set[str]) -> dict[str, Any]:
    hit = len(gold & got)
    recall = hit / len(gold) if gold else 1.0
    return {"gold": len(gold), "listed": len(got), "correct": hit, "wrong": len(got - gold),
            "missed": len(gold - got), "exact": gold == got,
            "threshold": recall >= MIN_RECALL and not (got - gold),
            "count_exact": len(got) == len(gold),
            "count_threshold": abs(len(got) - len(gold)) <= max(0, int(COUNT_TOLERANCE * len(gold)))}


def read_answers(path: str | Path) -> dict[str, dict[str, Any]]:
    """answers.jsonl: {"id", "contracts": [ids], "input_tokens": n (optional)} per line."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            a = json.loads(line)
            out[a["id"]] = a
    return out


def score(questions: list[dict[str, Any]], answers: dict[str, dict[str, Any]], scope: set[str],
          system: str = "") -> dict[str, Any]:
    """Only the questions the system answered count; contracts outside the scope are ignored."""
    rows = []
    for q in questions:
        a = answers.get(q["id"])
        if a is None:
            continue
        got = {str(c) for c in a.get("contracts") or []} & scope
        rows.append({"id": q["id"], "question": q["text"], "where": q["where"],
                     **list_verdict(set(q["gold"]), got), "input_tokens": int(a.get("input_tokens") or 0)})
    return {"system": system, "rules": RULES, "lists": rows, "summary": summarise(rows)}


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows) or 1
    gold = sum(x["gold"] for x in rows)
    listed = sum(x["listed"] for x in rows)
    found = sum(x["correct"] for x in rows)
    out: dict[str, Any] = {k: round(100 * sum(x[k] for x in rows) / n, 1)
                           for k in ("exact", "threshold", "count_exact", "count_threshold")}
    out.update(questions=len(rows), recall=round(found / gold, 3) if gold else None,
               precision=round(found / listed, 3) if listed else None,
               input_tokens_per_question=round(sum(x.get("input_tokens", 0) for x in rows) / n))
    return out


def compare(runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Every system on the questions all of them answered."""
    common = set.intersection(*({x["id"] for x in r["lists"]} for r in runs.values()))
    return {"questions": len(common),
            "systems": {name: summarise([x for x in r["lists"] if x["id"] in common]) for name, r in runs.items()}}


def markdown(cmp: dict[str, Any]) -> str:
    names = list(cmp["systems"])
    cols = [cmp["systems"][n] for n in names]
    rows = [("Lists exact (%)", "exact"), ("Lists threshold (%)", "threshold"), ("Counts exact (%)", "count_exact"),
            ("Counts threshold (%)", "count_threshold"), ("Recall per contract", "recall"),
            ("Precision per contract", "precision"), ("Model input tokens per question", "input_tokens_per_question")]
    lines = [f"# Brain set: the same {cmp['questions']} questions", "",
             "| | " + " | ".join(names) + " |", "| --- |" + " ---: |" * len(names)]
    for label, k in rows:
        lines.append(f"| {label} | " + " | ".join(f"{c[k]:,}" if isinstance(c[k], int) else str(c[k]) for c in cols) + " |")
    lines += ["", "Rules: " + "; ".join(f"{k}: {v}" for k, v in RULES.items()), ""]
    return "\n".join(lines)
