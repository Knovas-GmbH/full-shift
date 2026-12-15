# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Reading and writing corpora (one JSON document per line)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator

from .types import Document


def write_corpus(path: str | Path, docs: Iterable[Document]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d.to_dict(), ensure_ascii=False) + "\n")
            n += 1
    return n


def read_corpus(path: str | Path) -> Iterator[Document]:
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield Document.from_dict(json.loads(line))


def load_corpus(path: str | Path) -> dict[str, Document]:
    return {d.id: d for d in read_corpus(path)}
