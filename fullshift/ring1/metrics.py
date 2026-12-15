# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""nDCG@10, Recall@50 and MRR@10 per query, as trec_eval and BEIR compute them,
with percentile bootstrap intervals over queries. Standard library only.

- nDCG@k: gain = qrels grade, discount log2(rank + 1), ideal from all judged
  relevant documents (graded).
- Recall@k: relevant documents in the first k / all relevant documents.
- MRR@k: 1 / rank of the first relevant document in the first k, else 0.

A ranking may repeat a document; only its first position counts.
"""

from __future__ import annotations

import math
import random
from typing import Iterable, Sequence

METRICS = ("ndcg_at_10", "recall_at_50", "mrr_at_10")


def dedupe(ranking: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for d in ranking:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def ndcg_at(ranking: Sequence[str], rel: dict[str, int], k: int) -> float:
    gains = sorted((g for g in rel.values() if g > 0), reverse=True)
    if not gains:
        return 0.0
    dcg = sum(rel.get(d, 0) / math.log2(i + 2) for i, d in enumerate(dedupe(ranking)[:k]) if rel.get(d, 0) > 0)
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(gains[:k]))
    return dcg / idcg


def recall_at(ranking: Sequence[str], rel: dict[str, int], k: int) -> float:
    relevant = {d for d, g in rel.items() if g > 0}
    if not relevant:
        return 0.0
    return len(relevant & set(dedupe(ranking)[:k])) / len(relevant)


def mrr_at(ranking: Sequence[str], rel: dict[str, int], k: int) -> float:
    for i, d in enumerate(dedupe(ranking)[:k]):
        if rel.get(d, 0) > 0:
            return 1.0 / (i + 1)
    return 0.0


def per_query(ranking: Sequence[str], rel: dict[str, int]) -> dict[str, float]:
    return {"ndcg_at_10": ndcg_at(ranking, rel, 10), "recall_at_50": recall_at(ranking, rel, 50),
            "mrr_at_10": mrr_at(ranking, rel, 10)}


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def bootstrap_interval(values: Sequence[float], resamples: int = 2000, seed: int = 2027,
                       level: float = 0.95) -> tuple[float, float]:
    """Percentile bootstrap of the mean over queries."""
    if not values:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    lo = means[int((1 - level) / 2 * resamples)]
    hi = means[min(resamples - 1, int((1 + level) / 2 * resamples))]
    return (lo, hi)


def summarize(rows: list[dict[str, float]], resamples: int = 2000, seed: int = 2027) -> dict[str, dict[str, float]]:
    out = {}
    for m in METRICS:
        vals = [r[m] for r in rows]
        lo, hi = bootstrap_interval(vals, resamples, seed)
        out[m] = {"mean": mean(vals), "low": lo, "high": hi}
    return out


def paired_difference(a: dict[str, float], b: dict[str, float], resamples: int = 2000,
                      seed: int = 2027) -> dict[str, float] | None:
    """b minus a over the queries both runs answered: mean, 95 % interval, wins and losses."""
    common = sorted(set(a) & set(b))
    if not common:
        return None
    diffs = [b[q] - a[q] for q in common]
    lo, hi = bootstrap_interval(diffs, resamples, seed)
    return {"queries": len(common), "mean": mean(diffs), "low": lo, "high": hi,
            "better": sum(d > 1e-9 for d in diffs), "worse": sum(d < -1e-9 for d in diffs)}
