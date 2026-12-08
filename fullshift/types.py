# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Benchmark data types: the company's documents and the source changes replayed
for freshness jobs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Document:
    """One file of the fictional company, as every system receives it."""

    id: str
    title: str
    text: str
    path: str = ""            # where the file sits in the company's folders
    lang: str = "en"
    source: str = ""          # dataset the text comes from, e.g. "cuad"
    licence: str = ""         # licence of the source, e.g. "CC-BY-4.0"
    tier: str = "A"           # data tier A-D, see docs/01-method.md
    pages: list[int] = field(default_factory=list)  # char offset where each page starts
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Document":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


@dataclass
class Change:
    """A change in the source, replayed before a freshness job (track T6)."""

    kind: str                       # "upsert" or "delete"
    doc_id: str
    document: Document | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind, "doc_id": self.doc_id}
        if self.document is not None:
            d["document"] = self.document.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Change":
        doc = Document.from_dict(d["document"]) if d.get("document") else None
        return cls(kind=d["kind"], doc_id=d["doc_id"], document=doc)
