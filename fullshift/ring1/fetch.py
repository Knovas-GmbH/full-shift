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
    """deepset/germanquad is a script dataset, which current `datasets` no longer
    runs. Try the Hub's Parquet conversion first, then the original files the
    script itself downloads."""
    out = dest / "germanquad.jsonl"
    if out.exists() or list(dest.glob("*.json")):
        print(f"GermanQuAD: already present in {dest}")
        return
    try:
        from datasets import load_dataset  # type: ignore
        ds = load_dataset(dataset, revision="refs/convert/parquet")
        _write_splits(ds, out)
        return
    except Exception as e:                              # noqa: BLE001 - any failure: next route
        print(f"GermanQuAD: Parquet conversion not usable ({type(e).__name__}); trying the original files")
    _fetch_script_urls(dataset, "germanquad.py", dest)


def _write_splits(ds, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("w", encoding="utf-8") as f:
        for split, part in ds.items():
            for rec in part:
                rec = dict(rec)
                rec.setdefault("_split", split)
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                n += 1
    print(f"HF: wrote {n} records to {out}")


def _fetch_script_urls(dataset: str, script: str, dest: Path) -> None:
    """Read the download URLs from a dataset's loading script (without running it)
    and fetch them; JSON files are kept, zip archives are unpacked to their JSON."""
    import re
    import zipfile
    from huggingface_hub import hf_hub_download  # type: ignore
    code = Path(hf_hub_download(dataset, script, repo_type="dataset")).read_text(encoding="utf-8")
    urls = sorted(set(re.findall(r"https?://[^\s\"']+\.(?:zip|json)", code)))
    if not urls:
        raise SystemExit(f"{dataset}: no download URL found in {script}")
    dest.mkdir(parents=True, exist_ok=True)
    for url in urls:
        target = dest / url.rsplit("/", 1)[-1]
        print(f"downloading {url}")
        with urllib.request.urlopen(url, timeout=600) as r, target.open("wb") as f:
            shutil.copyfileobj(r, f)
        if target.suffix == ".zip":
            with zipfile.ZipFile(target) as z:
                for m in z.namelist():
                    if m.endswith(".json") and not Path(m).name.startswith("."):
                        (dest / Path(m).name).write_bytes(z.read(m))
            target.unlink()
    print(f"wrote {', '.join(p.name for p in sorted(dest.glob('*.json')))}")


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
        _write_splits(load_dataset(dataset, config), dest / fname)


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
