# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Download the ring 1 sources into data/raw/ring1 (git-ignored, never committed).

  germanquad  Hugging Face deepset/germanquad (train + test), CC BY 4.0
  squad       SQuAD v1.1 train and dev JSON from the official site, CC BY-SA 4.0
  legalquad   Hugging Face mteb/LegalQuAD (corpus, queries, qrels)
  cuad        CUAD v1 from Zenodo, CC BY 4.0 (the same download as the legal pack)

Dataset ids can be overridden, for a mirror or a later revision. If a download
is refused, put the files in the folder by hand: the builders also read the
original SQuAD-format JSON (GermanQuAD_train.json, GermanQuAD_test.json) and a
BEIR folder (corpus.jsonl, queries.jsonl, qrels/test.tsv).
"""

from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path

from .. import fetch as base

GERMANQUAD_HF = "deepset/germanquad"
LEGALQUAD_HF = "mteb/LegalQuAD"
SQUAD_URLS = {
    "train-v1.1.json": "https://rajpurkar.github.io/SQuAD-explorer/dataset/train-v1.1.json",
    "dev-v1.1.json": "https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v1.1.json",
}


def fetch_germanquad(dest: Path, dataset: str = GERMANQUAD_HF) -> None:
    out = dest / "germanquad.jsonl"
    if out.exists() or list(dest.glob("*.json")):
        print(f"GermanQuAD: already present in {dest}")
        return
    base._export_hf(dataset, None, out)


def fetch_squad(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for name, url in SQUAD_URLS.items():
        target = dest / name
        if target.exists():
            print(f"SQuAD: {target} already present")
            continue
        print(f"SQuAD: downloading {url}")
        with urllib.request.urlopen(url, timeout=600) as r, target.open("wb") as f:
            shutil.copyfileobj(r, f)


def fetch_legalquad(dest: Path, dataset: str = LEGALQUAD_HF) -> None:
    """MTEB keeps corpus, queries and qrels as three configs of one dataset."""
    if (dest / "corpus.jsonl").exists():
        print(f"LegalQuAD: already present in {dest}")
        return
    try:
        from datasets import load_dataset  # type: ignore
    except ImportError:
        raise SystemExit("Hugging Face datasets are needed: pip install 'full-shift[hf]'") from None
    dest.mkdir(parents=True, exist_ok=True)
    for config, fname in (("corpus", "corpus.jsonl"), ("queries", "queries.jsonl"), ("default", "qrels.jsonl")):
        ds = load_dataset(dataset, config)
        n = 0
        with (dest / fname).open("w", encoding="utf-8") as f:
            for split, part in ds.items():
                for rec in part:
                    rec = dict(rec)
                    rec.setdefault("_split", split)
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                    n += 1
        print(f"LegalQuAD: wrote {n} {config} records")


def fetch_all(raw: Path, only: list[str]) -> None:
    jobs = {
        "germanquad": lambda: fetch_germanquad(raw / "germanquad"),
        "squad": lambda: fetch_squad(raw / "squad"),
        "legalquad": lambda: fetch_legalquad(raw / "legalquad"),
        "cuad": lambda: base.fetch_cuad(raw / "cuad"),
    }
    for name in only or list(jobs):
        if name not in jobs:
            raise SystemExit(f"unknown ring 1 source {name!r}")
        (raw / name).mkdir(parents=True, exist_ok=True)
        jobs[name]()
