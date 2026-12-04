# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Download the verified datasets. Run where the internet is reachable.

Downloads go to data/raw/ (git-ignored). Nothing downloaded is ever committed:
the repository holds only code, job definitions and documentation.
"""

from __future__ import annotations

import json
import shutil
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

CUAD_URL = "https://zenodo.org/records/4595826/files/CUAD_v1.zip?download=1"
OLD_DATASETS = {
    "laws": "openlegaldata/laws-germany",
    "cases": "openlegaldata/court-decisions-germany",
    "citations": "openlegaldata/legal-citation-graph-germany",
}
OLD_DEFAULT_CONFIG = "dump-20260520"
BSARD_DATASET = "maastrichtlawtech/bsard"


def fetch_cuad(dest: Path, keep_pdfs: bool = False) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / "CUAD_v1.json"
    if target.exists():
        print(f"CUAD: {target} already present")
        return target
    zpath = dest / "CUAD_v1.zip"
    if not zpath.exists():
        print(f"CUAD: downloading {CUAD_URL}")
        with urllib.request.urlopen(CUAD_URL, timeout=600) as r, zpath.open("wb") as f:
            shutil.copyfileobj(r, f)
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        member = next((n for n in names if n.endswith("CUAD_v1.json")), None)
        if member is None:
            raise SystemExit(f"CUAD zip has no CUAD_v1.json; members start with {names[:5]}")
        with z.open(member) as src, target.open("wb") as out:
            shutil.copyfileobj(src, out)
        if keep_pdfs:
            pdf_dir = dest / "pdf"
            pdf_dir.mkdir(exist_ok=True)
            for n in names:
                if n.lower().endswith(".pdf"):
                    (pdf_dir / Path(n).name).write_bytes(z.read(n))
    print(f"CUAD: wrote {target}")
    return target


def _export_hf(name: str, config: str | None, out: Path) -> int:
    try:
        from datasets import load_dataset  # type: ignore
    except ImportError:
        raise SystemExit("Hugging Face datasets are needed: pip install 'full-shift[hf]'") from None
    print(f"HF: loading {name} ({config or 'default'})")
    ds = load_dataset(name, config) if config else load_dataset(name)
    splits: dict[str, Any] = ds if hasattr(ds, "keys") else {"train": ds}
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("w", encoding="utf-8") as f:
        for split, part in splits.items():
            for rec in part:
                rec = dict(rec)
                rec.setdefault("_split", split)
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                n += 1
    print(f"HF: wrote {n} records to {out}")
    return n


def fetch_openlegaldata(dest: Path, config: str = OLD_DEFAULT_CONFIG) -> None:
    """Needs a Hugging Face account that accepted the dataset's terms
    (set HF_TOKEN). Use config '<dump>-1k' for a small sample."""
    for part, name in OLD_DATASETS.items():
        out = dest / f"{part}.jsonl"
        if out.exists():
            print(f"Open Legal Data: {out} already present")
            continue
        _export_hf(name, config, out)


def fetch_bsard(dest: Path) -> None:
    for config in ("corpus", "questions"):
        out = dest / f"{config}.jsonl"
        if out.exists():
            print(f"BSARD: {out} already present")
            continue
        _export_hf(BSARD_DATASET, config, out)
