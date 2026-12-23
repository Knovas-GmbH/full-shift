# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""The job card: the explainable unit of the benchmark.

Every benchmark item is one real task someone in a company does. A card says
who does it, what the system gets, what counts as done in plain words, how
severe each kind of error is, where the gold answer comes from and under which
licence. See docs/02-job-card.md.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

TRACKS = {
    "T1": "Retrieval",
    "T2": "Messy documents",
    "T3": "Multi-source",
    "T4": "Grounded answers",
    "T5": "Structured knowledge",
    "T6": "Freshness",
    "T7": "Agent access",
    "T8": "Operations",
}

# How a job is executed and scored. See fullshift/tasks.py.
JOB_TYPES = {
    "lookup",          # find a passage; scored by rank of gold evidence
    "extract_fields",  # fill a form or checklist from one document
    "compare",         # fill the same fields for several documents
    "answer",          # answer with verbatim quotes, or say "not found"
    "list",            # return an exact set of documents
    "freshness",       # apply source changes, then answer
    "sourced_answer",  # answer in free text and name the sources; no quotes needed
}

TIERS = {"A", "B", "C", "D"}
LICENCE_CLASSES = {"open", "share-alike", "non-commercial", "restricted"}
SPLITS = {"dev", "validation", "sealed"}
SEVERITIES = {"critical", "major", "minor"}


@dataclass
class Source:
    dataset: str
    licence: str
    url: str = ""


@dataclass
class JobCard:
    id: str                       # e.g. "L-04:cuad:acme-supply-agreement"
    pack: str                     # "legal"
    job: str                      # catalogue job id, e.g. "L-04"
    track: str                    # "T1".."T8"
    job_type: str                 # see JOB_TYPES
    real_job: str                 # plain words: who does this and why
    persona: str                  # who asks, e.g. "associate"
    input: dict[str, Any]         # what the system receives
    gold: dict[str, Any]          # the expected output and its evidence
    pass_rule: str                # plain words, checkable by a person
    pass_params: dict[str, Any] = field(default_factory=dict)  # machine form of the rule
    severity: dict[str, str] = field(default_factory=dict)     # error kind -> severity
    tier: str = "A"
    sources: list[Source] = field(default_factory=list)
    licence_class: str = "open"
    difficulty: dict[str, Any] = field(default_factory=dict)
    group: str = ""               # jobs sharing a group always land in the same split
    split: str | None = None
    version: str = "0.1"
    authors: list[str] = field(default_factory=list)
    reviewers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "JobCard":
        d = dict(d)
        d["sources"] = [Source(**s) for s in d.get("sources", [])]
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})

    def validate(self) -> list[str]:
        """Return a list of problems; empty means the card is valid."""
        errors: list[str] = []
        if not self.id:
            errors.append("id is empty")
        if self.track not in TRACKS:
            errors.append(f"track {self.track!r} is not one of {sorted(TRACKS)}")
        if self.job_type not in JOB_TYPES:
            errors.append(f"job_type {self.job_type!r} is not one of {sorted(JOB_TYPES)}")
        if self.tier not in TIERS:
            errors.append(f"tier {self.tier!r} is not one of {sorted(TIERS)}")
        if self.licence_class not in LICENCE_CLASSES:
            errors.append(f"licence_class {self.licence_class!r} is not one of {sorted(LICENCE_CLASSES)}")
        if self.split is not None and self.split not in SPLITS:
            errors.append(f"split {self.split!r} is not one of {sorted(SPLITS)}")
        for name in ("real_job", "persona", "pass_rule"):
            if not getattr(self, name).strip():
                errors.append(f"{name} is empty: every job must be explainable")
        if not self.sources:
            errors.append("sources is empty: every job must name where its gold answer comes from")
        for kind, sev in self.severity.items():
            if sev not in SEVERITIES:
                errors.append(f"severity of {kind!r} is {sev!r}, not one of {sorted(SEVERITIES)}")
        if not self.group:
            errors.append("group is empty: needed so related jobs share a split")
        errors.extend(_validate_shape(self))
        return errors


def _validate_shape(card: JobCard) -> list[str]:
    """Check that input and gold carry what the job type needs."""
    need: dict[str, tuple[list[str], list[str]]] = {
        "lookup": (["query"], ["evidence"]),
        "extract_fields": (["document", "fields"], ["fields"]),
        "compare": (["documents", "fields"], ["cells"]),
        "answer": (["question"], ["answerable"]),
        "list": (["question"], ["documents"]),
        "freshness": (["changes", "question"], ["must_contain", "must_not_contain"]),
        "sourced_answer": (["question"], ["answerable", "evidence"]),
    }
    if card.job_type not in need:
        return []
    errors = []
    in_keys, gold_keys = need[card.job_type]
    for k in in_keys:
        if k not in card.input:
            errors.append(f"input.{k} is missing for job_type {card.job_type}")
    for k in gold_keys:
        if k not in card.gold:
            errors.append(f"gold.{k} is missing for job_type {card.job_type}")
    if card.job_type == "sourced_answer":
        errors.extend(_sourced_answer_shape(card))
    return errors


_SOURCED_INPUT = {"question", "k", "kind"}
_SOURCED_GOLD = {"answerable", "evidence", "must_contain", "must_not_contain", "members", "non_members", "count"}
LIST_RULES = ("exact", "threshold")


def _texts(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x.strip() for x in v)


def _sourced_answer_shape(card: JobCard) -> list[str]:
    """A misspelt key would silently weaken the rule, so unknown ones are refused."""
    g = card.gold
    errors = [f"input.{k} is unknown for job_type sourced_answer" for k in sorted(set(card.input) - _SOURCED_INPUT)]
    errors += [f"gold.{k} is unknown for job_type sourced_answer" for k in sorted(set(g) - _SOURCED_GOLD)]
    if "answerable" in g and not isinstance(g["answerable"], bool):
        errors.append("gold.answerable is not true or false")
    if "evidence" in g and not _texts(g["evidence"]):
        errors.append("gold.evidence is not a list of at least one source id")
    for k in ("must_contain", "must_not_contain"):
        v = g.get(k, [])
        if not isinstance(v, list) or not all(_texts([x]) or _texts(x) for x in v):
            errors.append(f"gold.{k} is not a list of values, each a text or a list of spellings")
    for k in ("members", "non_members"):
        v = g.get(k, [])
        if not isinstance(v, list) or not all(
                isinstance(m, dict) and _texts([m.get("id")]) and not set(m) - {"id", "names"}
                and _texts(m.get("names", ["-"])) for m in v):
            errors.append(f"gold.{k} is not a list of {{id, names}}")
    count = g.get("count", 0)
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        errors.append("gold.count is not a whole number")
    if card.pass_params.get("rule", "exact") not in LIST_RULES:
        errors.append(f"pass_params.rule is not one of {list(LIST_RULES)}")
    expects = [k for k in ("must_contain", "members", "count") if g.get(k) or (k == "count" and k in g)]
    if g.get("answerable") is True and not expects:
        errors.append("gold holds nothing to expect: give must_contain, members or count")
    if g.get("answerable") is False and expects:
        errors.append(f"a question without an answer cannot expect {expects[0]}")
    return errors


def write_jobs(path: str | Path, cards: Iterable[JobCard]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for card in cards:
            f.write(json.dumps(card.to_dict(), ensure_ascii=False) + "\n")
            n += 1
    return n


def read_jobs(path: str | Path) -> Iterator[JobCard]:
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield JobCard.from_dict(json.loads(line))


def json_schema() -> dict[str, Any]:
    """JSON Schema of a job card, for tools outside Python."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Full Shift job card",
        "type": "object",
        "required": ["id", "pack", "job", "track", "job_type", "real_job", "persona",
                     "input", "gold", "pass_rule", "tier", "sources", "licence_class", "group"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "pack": {"type": "string"},
            "job": {"type": "string"},
            "track": {"enum": sorted(TRACKS)},
            "job_type": {"enum": sorted(JOB_TYPES)},
            "real_job": {"type": "string", "minLength": 1},
            "persona": {"type": "string", "minLength": 1},
            "input": {"type": "object"},
            "gold": {"type": "object"},
            "pass_rule": {"type": "string", "minLength": 1},
            "pass_params": {"type": "object"},
            "severity": {"type": "object", "additionalProperties": {"enum": sorted(SEVERITIES)}},
            "tier": {"enum": sorted(TIERS)},
            "sources": {
                "type": "array", "minItems": 1,
                "items": {"type": "object", "required": ["dataset", "licence"],
                          "properties": {"dataset": {"type": "string"},
                                         "licence": {"type": "string"},
                                         "url": {"type": "string"}}},
            },
            "licence_class": {"enum": sorted(LICENCE_CLASSES)},
            "difficulty": {"type": "object"},
            "group": {"type": "string", "minLength": 1},
            "split": {"enum": sorted(SPLITS) + [None]},
            "version": {"type": "string"},
            "authors": {"type": "array", "items": {"type": "string"}},
            "reviewers": {"type": "array", "items": {"type": "string"}},
        },
    }
