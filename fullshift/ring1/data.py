# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Reading and writing ring 1 sets: corpus.jsonl, queries.jsonl, qrels.tsv, meta.json."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


@dataclass
class RingSet:
    name: str
    profile: str
    language: str
    corpus: dict[str, dict[str, str]]            # doc id -> {"text", "title"?, "path"?}
    queries: dict[str, str]                      # query id -> text
    qrels: dict[str, dict[str, int]]             # query id -> doc id -> grade (> 0 relevant)
    meta: dict[str, Any] = field(default_factory=dict)

    def chars(self) -> int:
        return sum(len(d.get("text", "")) for d in self.corpus.values())

    def judged_queries(self) -> list[str]:
        return [q for q in self.queries if any(g > 0 for g in self.qrels.get(q, {}).values())]

    def unjudged_queries(self) -> list[str]:
        """Queries with no relevant document (e.g. names absent from the corpus): scored apart."""
        return [q for q in self.queries if q not in set(self.judged_queries())]

    def documents(self) -> list[dict[str, str]]:
        """The corpus as Full Shift documents. Ids carry the set name, so sets can share a system.
        Titles are neutral (the id): a title is searchable text in many systems and must not
        leak words that the body does not hold. Only a set about names (`own_titles` in its
        meta) passes the documents' own titles and paths."""
        out = []
        for doc_id, d in self.corpus.items():
            gid = global_id(self.name, doc_id)
            title, path = gid, f"/ring1/{self.name}/{doc_id}.txt"
            if self.own_titles:
                title, path = d.get("title", ""), d.get("path", "")
                if not title or not path:
                    raise SystemExit(f"{gid}: a set with own titles needs a title and a path for every document")
            out.append({"id": gid, "title": title, "path": path, "text": d["text"]})
        return out

    @property
    def own_titles(self) -> bool:
        return self.meta.get("own_titles") is True

    @property
    def in_mean(self) -> bool:
        """Whether the set counts in the mean of sets (`in_mean: false` in its meta leaves it out)."""
        return self.meta.get("in_mean") is not False

    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for q in sorted(self.queries):
            h.update(f"q\t{q}\t{self.queries[q]}\n".encode())
            for d, g in sorted(self.qrels.get(q, {}).items()):
                h.update(f"r\t{q}\t{d}\t{g}\n".encode())
        for d in sorted(self.corpus):
            h.update(f"d\t{d}\t{hashlib.sha256(self.corpus[d]['text'].encode()).hexdigest()}\n".encode())
            if self.own_titles:
                h.update(f"n\t{d}\t{self.corpus[d].get('title', '')}\t{self.corpus[d].get('path', '')}\n".encode())
        return h.hexdigest()[:16]


def global_id(set_name: str, doc_id: str) -> str:
    return f"{set_name}--{doc_id}"


def local_id(set_name: str, gid: str) -> str | None:
    prefix = f"{set_name}--"
    return gid[len(prefix):] if gid.startswith(prefix) else None


def write_set(s: RingSet, root: Path) -> Path:
    d = root / s.profile / s.name
    d.mkdir(parents=True, exist_ok=True)
    with (d / "corpus.jsonl").open("w", encoding="utf-8") as f:
        for doc_id, doc in s.corpus.items():
            f.write(json.dumps({"_id": doc_id, **doc}, ensure_ascii=False) + "\n")
    with (d / "queries.jsonl").open("w", encoding="utf-8") as f:
        for qid, text in s.queries.items():
            f.write(json.dumps({"_id": qid, "text": text}, ensure_ascii=False) + "\n")
    with (d / "qrels.tsv").open("w", encoding="utf-8") as f:
        f.write("query-id\tcorpus-id\tscore\n")
        for qid, rel in s.qrels.items():
            for doc_id, g in rel.items():
                f.write(f"{qid}\t{doc_id}\t{g}\n")
    meta = {**s.meta, "name": s.name, "profile": s.profile, "language": s.language,
            "documents": len(s.corpus), "queries": len(s.queries), "judged_queries": len(s.judged_queries()),
            "characters": s.chars(), "fingerprint": s.fingerprint()}
    (d / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return d


def read_set(d: Path) -> RingSet:
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    corpus = {}
    for rec in _jsonl(d / "corpus.jsonl"):
        doc_id = str(rec.pop("_id"))
        corpus[doc_id] = {k: str(v) for k, v in rec.items() if k in ("text", "title", "path")}
    queries = {str(r["_id"]): str(r["text"]) for r in _jsonl(d / "queries.jsonl")}
    qrels = read_qrels(d / "qrels.tsv")
    return RingSet(meta["name"], meta["profile"], meta.get("language", ""), corpus, queries, qrels, meta)


def read_qrels(path: Path) -> dict[str, dict[str, int]]:
    qrels: dict[str, dict[str, int]] = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        parts = line.rstrip("\n").split("\t")
        if n == 0 and parts[0] in ("query-id", "query_id", "qid"):
            continue
        if len(parts) < 2:
            continue
        g = int(float(parts[2])) if len(parts) > 2 and parts[2] else 1
        qrels.setdefault(parts[0], {})[parts[1]] = g
    return qrels


def read_profile(root: Path, profile: str, only: Iterable[str] = ()) -> list[RingSet]:
    base = root / profile
    if not base.is_dir():
        raise SystemExit(f"no {profile} sets under {root}; run `fullshift ring1 build` first")
    names = sorted(p.name for p in base.iterdir() if (p / "meta.json").exists())
    only = [x for x in only if x]
    if only:
        missing = [x for x in only if x not in names]
        if missing:
            raise SystemExit(f"sets not built: {', '.join(missing)}")
        names = [n for n in names if n in only]
    return [read_set(base / n) for n in names]


def _jsonl(path: Path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)
