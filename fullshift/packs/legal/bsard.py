# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Legal jobs from BSARD: real legal questions from Belgian citizens, matched by
jurists to statutory articles (French). Licence CC BY-NC-SA 4.0: these jobs are
marked non-commercial and are only built with --include-non-commercial; they
may be used internally, not for published or marketing results, unless the
authors give permission.

Inputs, as exported by `fullshift fetch`:
  bsard/corpus.jsonl     one record per article
  bsard/questions.jsonl  one record per question, with the ids of relevant articles

Jobs built here: L-01 (French citizen questions).
"""

from __future__ import annotations

import random
import re
from pathlib import Path
from typing import Any

from ...build import PackBuild, iter_jsonl
from ...textutil import normalize, slugify
from ...types import Document

FOLDER = "/Auslandsrecht/Belgien"
REAL_SPLITS = {"train", "test"}
FIELDS = {
    "corpus.id": ["id", "article_id"],
    "corpus.text": ["article", "text", "content"],
    "corpus.title": ["reference", "law_type", "code", "description"],
    "questions.id": ["id", "question_id"],
    "questions.text": ["question"],
    "questions.articles": ["article_ids", "relevant_articles", "articles"],
}


def _get(rec: dict[str, Any], name: str) -> Any:
    for key in FIELDS[name]:
        v = rec.get(key)
        if v not in (None, ""):
            return v
    return None


def _ids(v: Any) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x for x in re.split(r"[,\s;]+", str(v or "")) if x]


def build(b: PackBuild, raw: Path, seed: int, cap: int = 2000) -> None:
    corpus_path, q_path = raw / "corpus.jsonl", raw / "questions.jsonl"
    if not (corpus_path.exists() and q_path.exists()):
        b.note(f"BSARD: {raw} incomplete, French L-01 jobs skipped")
        return
    b.record_input(corpus_path)
    b.record_input(q_path)
    articles: set[str] = set()
    for rec in iter_jsonl(corpus_path):
        aid, text = _get(rec, "corpus.id"), _get(rec, "corpus.text")
        if aid is None or not text:
            raise SystemExit(f"{corpus_path}: record without id or text; keys: {sorted(rec)}")
        aid = str(aid)
        articles.add(aid)
        title = normalize(str(_get(rec, "corpus.title") or f"Article {aid}"))
        b.add_doc(Document(
            id=f"bsard-art-{aid}", title=title[:300], text=normalize(str(text)),
            path=f"{FOLDER}/{slugify(title, 40)}-{aid}.txt", lang="fr", source="bsard",
            licence="CC-BY-NC-SA-4.0", tier="A"))
    # Only the real citizen questions: BSARD's "train" (886) and "test" (222)
    # splits. The questions file on Hugging Face also holds other rows (about
    # 113,000) that are not the jurist-labelled citizen questions; they are left out.
    questions, skipped = [], {}
    for rec in iter_jsonl(q_path):
        split = str(rec.get("_split", "train"))
        if split in REAL_SPLITS:
            questions.append(rec)
        else:
            skipped[split] = skipped.get(split, 0) + 1
    if skipped:
        b.note(f"BSARD: left out question rows outside {sorted(REAL_SPLITS)}: {skipped}")
    rng = random.Random(seed + 3)
    rng.shuffle(questions)
    made = 0
    for rec in questions:
        if made >= cap:
            break
        qid, text = _get(rec, "questions.id"), _get(rec, "questions.text")
        rel = [a for a in _ids(_get(rec, "questions.articles")) if a in articles]
        if qid is None or not text or not rel:
            continue
        b.card("L-01", f"bsard:q:{qid}", input={"query": normalize(str(text)), "k": 10},
               gold={"evidence": [{"doc_id": f"bsard-art-{a}"} for a in rel]},
               group=f"bsard-q:{qid}", sources=["bsard"],
               pass_params={"rule": "hit_in_top_k", "k": 5},
               difficulty={"lang": "fr", "form": "citizen_question", "relevant_articles": len(rel)})
        made += 1
    b.note(f"BSARD: {len(articles)} articles, {made} French L-01 jobs (non-commercial licence)")
