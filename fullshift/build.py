# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Shared machinery for pack builders: catalogue, job cards, splits, output files."""

from __future__ import annotations

import hashlib
import json
import os
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any, Iterable

from . import __version__
from .corpus import write_corpus
from .jobcard import JobCard, Source, write_jobs
from .splits import PUBLIC_KEY, assign, seal_key
from .textutil import normalize, word_count
from .types import Document

# Verified sources. licence_class decides where jobs may be used (docs/04-datasets.md).
SOURCES: dict[str, dict[str, str]] = {
    "cuad": {"dataset": "CUAD v1 (Contract Understanding Atticus Dataset)", "licence": "CC-BY-4.0",
             "licence_class": "open", "url": "https://www.atticusprojectai.org/cuad"},
    "openlegaldata": {"dataset": "Open Legal Data (German court decisions, laws, citations)",
                      "licence": "ODbL-1.0", "licence_class": "share-alike",
                      "url": "https://openlegaldata.io/open-data"},
    "bsard": {"dataset": "BSARD (Belgian Statutory Article Retrieval Dataset)",
              "licence": "CC-BY-NC-SA-4.0", "licence_class": "non-commercial",
              "url": "https://huggingface.co/datasets/maastrichtlawtech/bsard"},
}


def source(name: str) -> Source:
    s = SOURCES[name]
    return Source(dataset=s["dataset"], licence=s["licence"], url=s["url"])


def load_toml(pack: str, name: str) -> dict[str, Any]:
    with resources.files(f"fullshift.packs.{pack}").joinpath(name).open("rb") as f:
        return tomllib.load(f)


def load_catalogue(pack: str) -> dict[str, dict[str, Any]]:
    return {j["id"]: j for j in load_toml(pack, "catalogue.toml")["job"]}


@dataclass
class PackBuild:
    """Collects documents and job cards while a pack is built."""

    pack: str
    catalogue: dict[str, dict[str, Any]]
    docs: dict[str, Document] = field(default_factory=dict)
    cards: list[JobCard] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    inputs: dict[str, str] = field(default_factory=dict)  # file -> sha256

    def add_doc(self, doc: Document) -> None:
        if doc.id in self.docs:
            raise ValueError(f"duplicate document id {doc.id}")
        self.docs[doc.id] = doc

    def card(self, job: str, key: str, *, input: dict[str, Any], gold: dict[str, Any],
             group: str, sources: list[str], pass_params: dict[str, Any] | None = None,
             severity: dict[str, str] | None = None, tier: str | None = None,
             difficulty: dict[str, Any] | None = None, persona: str | None = None) -> JobCard:
        entry = self.catalogue[job]
        classes = {SOURCES[s]["licence_class"] for s in sources}
        licence_class = next((c for c in ("non-commercial", "restricted", "share-alike", "open")
                              if c in classes), "open")
        c = JobCard(
            id=f"{job}:{key}", pack=self.pack, job=job, track=entry["track"],
            job_type=entry["job_type"], real_job=entry["real_job"],
            persona=persona or entry["persona"], input=input, gold=gold,
            pass_rule=entry["pass_rule"], pass_params=pass_params or {},
            severity=severity or {}, tier=tier or entry["tier"],
            sources=[source(s) for s in sources], licence_class=licence_class,
            difficulty=difficulty or {}, group=group, version=__version__,
            authors=["full-shift builder " + __version__],
        )
        self.cards.append(c)
        return c

    def note(self, text: str) -> None:
        self.notes.append(text)
        print(f"[{self.pack}] {text}")

    def record_input(self, path: Path) -> None:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        self.inputs[str(path)] = h.hexdigest()


def overlap_band(query: str, gold_text: str) -> str:
    """How many of the query's words appear in the gold text: low, mid or high.
    Lets results be reported by how much a question copies the document's wording."""
    q = {w.lower() for w in normalize(query).split() if len(w) > 3}
    if not q:
        return "low"
    g = normalize(gold_text).lower()
    share = sum(1 for w in q if w in g) / len(q)
    return "high" if share >= 0.6 else "mid" if share >= 0.3 else "low"


def finish(build: PackBuild, out_dir: Path, sealed_dir: Path, params: dict[str, Any]) -> dict[str, Any]:
    """Validate cards, assign splits, write corpus, jobs and manifest."""
    key = seal_key()
    problems = []
    for c in build.cards:
        c.split = assign(c.group, key)
        errs = c.validate()
        if errs:
            problems.append(f"{c.id}: {'; '.join(errs)}")
    if problems:
        raise ValueError("invalid job cards:\n" + "\n".join(problems[:50]))
    ids = [c.id for c in build.cards]
    dupes = [i for i, n in Counter(ids).items() if n > 1]
    if dupes:
        raise ValueError(f"duplicate job ids: {dupes[:10]}")

    out_dir.mkdir(parents=True, exist_ok=True)
    write_corpus(out_dir / "corpus.jsonl", build.docs.values())
    by_split: dict[str, list[JobCard]] = {"dev": [], "validation": [], "sealed": []}
    for c in build.cards:
        by_split[c.split].append(c)
    write_jobs(out_dir / "jobs" / "dev.jsonl", by_split["dev"])
    write_jobs(out_dir / "jobs" / "validation.jsonl", by_split["validation"])
    write_jobs(sealed_dir / "jobs.jsonl", by_split["sealed"])

    manifest = {
        "pack": build.pack,
        "builder_version": __version__,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seal_key": "public (NOT secret)" if key == PUBLIC_KEY
                    else "secret, fingerprint " + hashlib.sha256(key).hexdigest()[:12],
        "params": params,
        "inputs": build.inputs,
        "documents": {
            "total": len(build.docs),
            "by_source": dict(Counter(d.source for d in build.docs.values())),
            "by_language": dict(Counter(d.lang for d in build.docs.values())),
            "words": sum(word_count(d.text) for d in build.docs.values()),
        },
        "jobs": {
            "total": len(build.cards),
            "by_job": dict(sorted(Counter(c.job for c in build.cards).items())),
            "by_track": dict(sorted(Counter(c.track for c in build.cards).items())),
            "by_split": {k: len(v) for k, v in by_split.items()},
            "by_tier": dict(Counter(c.tier for c in build.cards)),
            "by_licence_class": dict(Counter(c.licence_class for c in build.cards)),
            "by_job_and_split": {f"{j}/{s}": n for (j, s), n in
                                 sorted(Counter((c.job, c.split) for c in build.cards).items())},
        },
        "notes": build.notes,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
    return manifest


def default_sealed_dir(pack: str) -> Path:
    return Path(os.environ.get("FULLSHIFT_SEALED_DIR", "sealed")) / pack


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)
