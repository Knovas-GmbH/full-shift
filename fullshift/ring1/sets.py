# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Ring 1 set builders (docs/11-ring1.md).

Each builder reads data downloaded by `fullshift ring1 fetch` (never committed)
and returns one RingSet per profile:

- internal: a small, fixed slice for measuring our own progress. Queries come
  from train or dev splits, never from the official test queries, so tuning on
  them cannot leak into a published number.
- public: the official test queries of the set, loaded alone into an emptied
  system, for numbers that can be published.

Every choice that samples uses a fixed seed. Counts that the literature reports
are checked and a mismatch is recorded as a warning in meta.json.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Iterator

from .data import RingSet

INTERNAL_CHAR_BUDGET = 15_000_000
"""The whole internal profile must stay below this many characters (SS-404)."""

LICENCES = {
    "germanquad": "CC BY 4.0 (deepset)",
    "squad": "CC BY-SA 4.0 (Rajpurkar et al.)",
    "legalquad": "see source repository (Hoppe et al., AIKE 2021); checked before publishing",
    "cuad": "CC BY 4.0 (The Atticus Project)",
}

EXPECTED = {
    "germanquad": {"test_queries": 2204, "test_passages": 474},
    "squad": {"validation_queries": 10570},
}


def _pid(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------- readers

def read_squad_like(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Flat records {id, title, context, question, split} from either the SQuAD
    JSON format (data -> paragraphs -> qas) or JSON Lines exported from Hugging
    Face (one question per line, nested or flat answers, split in `_split`)."""
    out: list[dict[str, Any]] = []
    for p in paths:
        split = _split_from_name(p.name)
        if p.suffix == ".json":
            raw = json.loads(p.read_text(encoding="utf-8"))
            for art in raw.get("data", []):
                title = str(art.get("title", ""))
                for para in art.get("paragraphs", []):
                    ctx = para["context"]
                    for qa in para.get("qas", []):
                        out.append({"id": str(qa["id"]), "title": title, "context": ctx,
                                    "question": qa["question"], "split": split})
        else:
            with p.open(encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    r = json.loads(line)
                    ctx = r.get("context") or r.get("paragraph") or ""
                    q = r.get("question") or r.get("query") or ""
                    if not ctx or not q:
                        continue
                    out.append({"id": str(r.get("id") or r.get("_id") or _pid(q + ctx)),
                                "title": str(r.get("title") or r.get("document_id") or ""),
                                "context": ctx, "question": q,
                                "split": _norm_split(r.get("_split") or r.get("split") or split)})
    return out


def _split_from_name(name: str) -> str:
    n = name.lower()
    for key, split in (("train", "train"), ("dev", "validation"), ("valid", "validation"), ("test", "test")):
        if key in n:
            return split
    return ""


def _norm_split(s: str) -> str:
    s = (s or "").lower()
    return {"dev": "validation", "val": "validation"}.get(s, s)


def _files(d: Path, patterns: tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    for pat in patterns:
        files += sorted(d.glob(pat))
    if not files:
        raise SystemExit(f"no input files in {d} (looked for {', '.join(patterns)}); run `fullshift ring1 fetch`")
    return files


def read_beir(d: Path) -> tuple[dict[str, dict[str, str]], dict[str, str], dict[str, dict[str, int]]]:
    """A BEIR / MTEB directory: corpus.jsonl, queries.jsonl, qrels/<split>.tsv or qrels.tsv
    (or qrels.jsonl as exported from Hugging Face)."""
    from .data import read_qrels
    corpus: dict[str, dict[str, str]] = {}
    for r in _jsonl(d / "corpus.jsonl"):
        doc_id = str(r.get("_id", r.get("id")))
        text = str(r.get("text", ""))
        title = str(r.get("title") or "")
        corpus[doc_id] = {"text": f"{title}\n\n{text}" if title and title not in text[:200] else text}
    queries = {str(r.get("_id", r.get("id"))): str(r["text"]) for r in _jsonl(d / "queries.jsonl")}
    qrels: dict[str, dict[str, int]] = {}
    tsvs = sorted((d / "qrels").glob("*.tsv")) if (d / "qrels").is_dir() else []
    if (d / "qrels.tsv").exists():
        tsvs.append(d / "qrels.tsv")
    for t in tsvs:
        for q, rel in read_qrels(t).items():
            qrels.setdefault(q, {}).update(rel)
    if (d / "qrels.jsonl").exists():
        for r in _jsonl(d / "qrels.jsonl"):
            q = str(r.get("query-id", r.get("query_id")))
            qrels.setdefault(q, {})[str(r.get("corpus-id", r.get("corpus_id")))] = int(float(r.get("score", 1)))
    if not corpus or not queries or not qrels:
        raise SystemExit(f"{d}: corpus, queries and qrels are all needed")
    return corpus, queries, qrels


def _jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


# --------------------------------------------------------------------- QA → retrieval

def _qa_set(name: str, profile: str, language: str, records: list[dict[str, Any]],
            passages: dict[str, str], meta: dict[str, Any]) -> RingSet:
    """Each question's relevant passage is the one it was asked on (grade 1)."""
    queries, qrels = {}, {}
    for r in records:
        pid = _pid(r["context"])
        if pid not in passages:
            continue
        queries[r["id"]] = r["question"]
        qrels[r["id"]] = {pid: 1}
    corpus = {pid: {"text": t} for pid, t in passages.items()}
    return RingSet(name, profile, language, corpus, queries, qrels, meta)


def _check(meta: dict[str, Any], what: str, got: int, expected: int | None) -> None:
    meta.setdefault("counts", {})[what] = got
    if expected is not None and got != expected:
        meta.setdefault("warnings", []).append(f"{what}: {got}, the literature reports {expected}")


def build_germanquad(raw: Path, seed: int = 2027, internal_queries: int = 300,
                     internal_distractors: int = 500) -> dict[str, RingSet]:
    """Public: all test questions over all test passages (as in MTEB GermanQuAD-Retrieval).
    Internal: `internal_queries` train questions over their passages plus
    `internal_distractors` other train passages."""
    recs = read_squad_like(_files(raw, ("*.json", "*.jsonl")))
    train = [r for r in recs if r["split"] == "train"]
    test = [r for r in recs if r["split"] == "test"]
    if not test or not train:
        raise SystemExit(f"GermanQuAD in {raw}: need train and test splits (found {len(train)} / {len(test)})")
    base = {"source": "GermanQuAD (deepset)", "licence": LICENCES["germanquad"], "seed": seed}

    pub_passages = {_pid(r["context"]): r["context"] for r in test}
    pmeta = {**base, "queries_from": "test split, all"}
    _check(pmeta, "test_queries", len(test), EXPECTED["germanquad"]["test_queries"])
    _check(pmeta, "test_passages", len(pub_passages), EXPECTED["germanquad"]["test_passages"])
    public = _qa_set("germanquad", "public", "de", test, pub_passages, pmeta)

    rng = random.Random(seed)
    chosen = rng.sample(train, min(internal_queries, len(train)))
    passages = {_pid(r["context"]): r["context"] for r in chosen}
    others = sorted({_pid(r["context"]): r["context"] for r in train if _pid(r["context"]) not in passages}.items())
    for pid, t in rng.sample(others, min(internal_distractors, len(others))):
        passages[pid] = t
    imeta = {**base, "queries_from": f"train split, {len(chosen)} sampled",
             "distractors": len(passages) - len({_pid(r['context']) for r in chosen})}
    internal = _qa_set("germanquad", "internal", "de", chosen, passages, imeta)
    return {"internal": internal, "public": public}


def build_squad(raw: Path, seed: int = 2027, internal_articles: int = 15, internal_queries: int = 300,
                public_queries: int = 500) -> dict[str, RingSet]:
    """Public: `public_queries` sampled validation questions over all validation paragraphs.
    Internal: `internal_queries` train questions from `internal_articles` sampled train
    articles, over all paragraphs of those articles."""
    recs = read_squad_like(_files(raw, ("*.json", "*.jsonl")))
    train = [r for r in recs if r["split"] == "train"]
    val = [r for r in recs if r["split"] == "validation"]
    if not train or not val:
        raise SystemExit(f"SQuAD in {raw}: need train and validation splits (found {len(train)} / {len(val)})")
    base = {"source": "SQuAD v1.1", "licence": LICENCES["squad"], "seed": seed}

    rng = random.Random(seed)
    val_passages = {_pid(r["context"]): r["context"] for r in val}
    chosen = rng.sample(val, min(public_queries, len(val)))
    pmeta = {**base, "queries_from": f"validation split, {len(chosen)} sampled"}
    _check(pmeta, "validation_queries", len(val), EXPECTED["squad"]["validation_queries"])
    _check(pmeta, "validation_passages", len(val_passages), None)
    public = _qa_set("squad", "public", "en", chosen, val_passages, pmeta)

    by_article: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in train:
        by_article[r["title"]].append(r)
    articles = rng.sample(sorted(by_article), min(internal_articles, len(by_article)))
    pool = [r for a in articles for r in by_article[a]]
    passages = {_pid(r["context"]): r["context"] for r in pool}
    iq = rng.sample(pool, min(internal_queries, len(pool)))
    imeta = {**base, "queries_from": f"train split, {len(iq)} questions from {len(articles)} articles",
             "articles": len(articles)}
    internal = _qa_set("squad", "internal", "en", iq, passages, imeta)
    return {"internal": internal, "public": public}


def build_legalquad(raw: Path, seed: int = 2027, dev_share: float = 0.4) -> dict[str, RingSet]:
    """LegalQuAD as published in BEIR form (MTEB LegalQuAD). LegalQuAD has no
    train split, so internal uses a fixed `dev_share` slice of the queries over
    the whole corpus, and public uses all queries. The public number therefore
    overlaps the dev slice; meta and the report say so."""
    corpus, queries, qrels = read_beir(raw)
    queries = {q: t for q, t in queries.items() if q in qrels}
    base = {"source": "LegalQuAD (Hoppe et al. 2021, MTEB form)", "licence": LICENCES["legalquad"], "seed": seed}
    rng = random.Random(seed)
    ids = sorted(queries)
    dev = set(rng.sample(ids, round(len(ids) * dev_share)))
    internal = RingSet("legalquad", "internal", "de", corpus, {q: queries[q] for q in ids if q in dev},
                       {q: qrels[q] for q in ids if q in dev},
                       {**base, "queries_from": f"dev slice, {len(dev)} of {len(ids)} queries"})
    public = RingSet("legalquad", "public", "de", corpus, queries, {q: qrels[q] for q in ids},
                     {**base, "queries_from": "all queries",
                      "overlap": f"{len(dev)} of {len(ids)} public queries are in the internal dev slice",
                      "dev_queries": sorted(dev)})
    return {"internal": internal, "public": public}


def build_cuad_contracts(cuad_json: Path, seed: int = 2027, internal_contracts: int = 30,
                         public_contracts: int = 60, min_share: float = 0.05,
                         max_share: float = 0.40) -> dict[str, RingSet]:
    """Contract finding: which contracts hold a clause of this kind?

    Documents are whole contracts. For each clause category present in
    `min_share`..`max_share` of all CUAD contracts (so the query neither hits
    almost every contract nor almost none), two queries: the category's CUAD
    description, and its short form. A contract is relevant (grade 1) when CUAD
    labels at least one span of that category in it. Internal and public use
    disjoint contract samples."""
    from ..packs.legal import cuad
    contracts, descriptions, _ = cuad.load(cuad_json)
    n = len(contracts)
    if n < internal_contracts + public_contracts:
        raise SystemExit(f"CUAD has {n} contracts, fewer than {internal_contracts} + {public_contracts}")
    share = defaultdict(int)
    for c in contracts:
        for cat in c.labels:
            share[cat] += 1
    cats = sorted(cat for cat, k in share.items()
                  if cat not in cuad.METADATA_CATEGORIES and min_share <= k / n <= max_share)
    rng = random.Random(seed)
    order = list(range(n))
    rng.shuffle(order)
    picks = {"internal": order[:internal_contracts],
             "public": order[internal_contracts:internal_contracts + public_contracts]}
    out = {}
    for profile, idx in picks.items():
        chosen = [contracts[i] for i in sorted(idx)]
        corpus = {f"c{i:03d}": {"text": contracts[i].text} for i in sorted(idx)}
        ids = [f"c{i:03d}" for i in sorted(idx)]
        queries, qrels = {}, {}
        for cat in cats:
            rel = {doc: 1 for doc, c in zip(ids, chosen) if cat in c.labels}
            if not rel:
                continue
            slug = cat.lower().replace(" ", "-").replace("/", "-")
            forms = {"desc": descriptions.get(cat, ""), "short": cuad.SHORT_QUERIES.get(cat, cat)}
            for form, text in forms.items():
                if text:
                    queries[f"{slug}::{form}"] = text
                    qrels[f"{slug}::{form}"] = dict(rel)
        meta = {"source": "CUAD v1 (The Atticus Project)", "licence": LICENCES["cuad"], "seed": seed,
                "unit": "contract", "categories": len({q.split('::')[0] for q in queries}),
                "category_rule": f"present in {min_share:.0%}..{max_share:.0%} of all {n} CUAD contracts",
                "queries_from": "category description and short form"}
        out[profile] = RingSet("cuad", profile, "en", corpus, queries, qrels, meta)
    return out


def build_local(d: Path, name: str, language: str, profile: str) -> RingSet:
    """A set already in BEIR form on disk (for example a team's own test set)."""
    corpus, queries, qrels = read_beir(d)
    return RingSet(name, profile, language, corpus, queries, {q: qrels.get(q, {}) for q in queries},
                   {"source": f"local: {d.name}", "licence": "own data, not for publication"})


BUILDERS = {
    "germanquad": ("germanquad", build_germanquad),
    "legalquad": ("legalquad", build_legalquad),
    "squad": ("squad", build_squad),
    "cuad": ("cuad/CUAD_v1.json", build_cuad_contracts),
}
"""Set name -> (path under the ring 1 raw directory, builder)."""


def build_all(raw: Path, only: Iterable[str] = (), seed: int = 2027,
              budget: int = INTERNAL_CHAR_BUDGET) -> dict[str, dict[str, RingSet]]:
    only = [x for x in only if x]
    unknown = [x for x in only if x not in BUILDERS]
    if unknown:
        raise SystemExit(f"unknown ring 1 sets: {', '.join(unknown)} (known: {', '.join(BUILDERS)})")
    built = {}
    for name, (rel, fn) in BUILDERS.items():
        if only and name not in only:
            continue
        built[name] = fn(raw / rel, seed=seed)
    check_budget([s["internal"] for s in built.values()], budget)
    return built


def check_budget(internal: list[RingSet], budget: int = INTERNAL_CHAR_BUDGET) -> int:
    total = sum(s.chars() for s in internal)
    if total > budget:
        sizes = ", ".join(f"{s.name} {s.chars():,}" for s in internal)
        raise SystemExit(f"internal profile holds {total:,} characters, above the budget of {budget:,} ({sizes})")
    return total
