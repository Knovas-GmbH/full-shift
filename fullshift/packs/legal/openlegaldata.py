# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Legal jobs from Open Legal Data: German laws, court decisions and the
citations between them (https://openlegaldata.io, ODbL 1.0).

Inputs (JSON Lines, one record per line), as exported by `fullshift fetch`:
  laws.jsonl       one record per statute section
  cases.jsonl      one record per court decision
  citations.jsonl  one record per citation edge (optional; needed for L-11)

The May 2026 dump documents `markdown_content` (clean text), `content` (HTML)
and `court.name`; its citation graph is keyed by slugs rather than database
ids. Other field names differ between dump versions, so every field is looked
up from a list of candidate names (FIELDS below), and laws and decisions can be
referenced by id or by slug. Override with --field-map, e.g.
  --field-map laws.text=markdown_content
`fullshift inspect FILE` prints the first records.

Jobs built here: L-01 (by citation, by heading, by case number) and L-11.
"""

from __future__ import annotations

import html
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from ...build import PackBuild, iter_jsonl, overlap_band
from ...textutil import normalize, slugify
from ...types import Document

LAW_FOLDER = "/Bibliothek/Gesetze"
CASE_FOLDER = "/Bibliothek/Rechtsprechung"

DEFAULT_BOOKS = ["BGB", "HGB", "ZPO", "StGB", "StPO", "GmbHG", "AktG", "InsO", "UWG", "KSchG",
                 "BetrVG", "ArbGG", "GG", "VwGO", "AO", "UStG", "EStG", "MarkenG", "UrhG", "PatG"]

FIELDS: dict[str, list[str]] = {
    "laws.id": ["id", "law_id", "slug"],
    "laws.slug": ["slug"],
    "laws.book": ["book_code", "book.code", "book", "jurabk", "law_book_code", "book_slug"],
    "laws.section": ["section", "number", "enbez", "paragraph"],
    "laws.title": ["title", "heading", "name"],
    "laws.text": ["markdown_content", "content", "text", "body"],
    "cases.id": ["id", "case_id", "slug"],
    "cases.slug": ["slug"],
    "cases.file_number": ["file_number", "aktenzeichen", "docket_number"],
    "cases.court": ["court.name", "court_name", "court.title", "court"],
    "cases.date": ["date", "decision_date"],
    "cases.ecli": ["ecli"],
    "cases.text": ["markdown_content", "content", "text", "body"],
    "citations.from": ["from_slug", "source_slug", "case_slug", "from_id", "source_id", "citing_id",
                       "case_id", "from", "source"],
    "citations.to": ["to_slug", "target_slug", "law_slug", "to_id", "target_id", "cited_id", "law_id",
                     "to", "target"],
    "citations.to_type": ["to_type", "target_type", "cited_type"],
    "citations.from_type": ["from_type", "source_type", "citing_type"],
}

_TAG = re.compile(r"<[^>]+>")


def _get(rec: dict[str, Any], path: str) -> Any:
    cur: Any = rec
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _field(rec: dict[str, Any], name: str, overrides: dict[str, str]) -> Any:
    candidates = [overrides[name]] if name in overrides else FIELDS[name]
    for c in candidates:
        v = _get(rec, c)
        if v not in (None, ""):
            if isinstance(v, dict):
                v = v.get("code") or v.get("name") or v.get("title") or v.get("slug")
            return v
    return None


def _clean(text: str) -> str:
    """Strip HTML tags and entities (Markdown passes through), keep paragraph breaks."""
    text = re.sub(r"</(p|div|h\d|li|br)\s*>|<br\s*/?>", "\n", text or "", flags=re.I)
    text = html.unescape(_TAG.sub("", text))
    lines = [normalize(l) for l in text.splitlines()]
    return "\n".join(l for l in lines if l).strip()


def _cite(section: str, book: str) -> str:
    s = normalize(str(section))
    if not s.startswith(("§", "Art")):
        s = f"§ {s}"
    return f"{s} {book}"


def _require(rec: dict[str, Any], names: list[str], overrides: dict[str, str], file: str) -> None:
    missing = [n for n in names if _field(rec, n, overrides) is None]
    if missing:
        raise SystemExit(
            f"{file}: cannot find {', '.join(missing)} in the first record. Keys present: "
            f"{sorted(rec.keys())}. Pass --field-map {missing[0]}=<key>.")


def _aliases(rec: dict[str, Any], kind: str, overrides: dict[str, str]) -> set[str]:
    return {str(v) for v in (_field(rec, f"{kind}.id", overrides), _field(rec, f"{kind}.slug", overrides))
            if v not in (None, "")}


def build(b: PackBuild, raw: Path, seed: int, overrides: dict[str, str], books: list[str] | None = None,
          max_cases: int = 5000, per_job_cap: int = 200) -> None:
    books = books or DEFAULT_BOOKS
    laws_path, cases_path, cit_path = raw / "laws.jsonl", raw / "cases.jsonl", raw / "citations.jsonl"
    if not laws_path.exists():
        b.note(f"Open Legal Data: {laws_path} missing, L-01 (German) and L-11 skipped")
        return
    rng = random.Random(seed + 1)

    # -- laws of the selected books; each law reachable by id and by slug
    b.record_input(laws_path)
    laws: dict[str, dict[str, Any]] = {}
    law_alias: dict[str, str] = {}
    first = True
    for rec in iter_jsonl(laws_path):
        if first:
            _require(rec, ["laws.id", "laws.book", "laws.section", "laws.text"], overrides, str(laws_path))
            first = False
        book = str(_field(rec, "laws.book", overrides) or "")
        if book not in books:
            continue
        text = _clean(str(_field(rec, "laws.text", overrides) or ""))
        if len(text) < 40:
            continue
        lid = str(_field(rec, "laws.id", overrides))
        section = str(_field(rec, "laws.section", overrides))
        title = normalize(str(_field(rec, "laws.title", overrides) or ""))
        laws[lid] = {"book": book, "section": section, "title": title, "text": text}
        for a in _aliases(rec, "laws", overrides):
            law_alias[a] = lid
    b.note(f"Open Legal Data: {len(laws)} statute sections from {len(set(l['book'] for l in laws.values()))} books")
    for lid, l in laws.items():
        cite = _cite(l["section"], l["book"])
        b.add_doc(Document(
            id=f"old-law-{slugify(lid, 60)}", title=f"{cite} {l['title']}".strip(), text=l["text"],
            path=f"{LAW_FOLDER}/{l['book']}/{slugify(cite)}.md", lang="de", source="openlegaldata",
            licence="ODbL-1.0", tier="A", meta={"book": l["book"], "section": l["section"], "citation": cite}))

    # -- citations: which decisions (by id or slug) cite which selected law sections
    citing: dict[str, set[str]] = defaultdict(set)    # law id -> citing decision keys
    if cit_path.exists():
        b.record_input(cit_path)
        first = True
        for n, rec in enumerate(iter_jsonl(cit_path), 1):
            if n % 1000000 == 0:
                print(f"[legal] Open Legal Data: {n} citations read", flush=True)
            if first:
                _require(rec, ["citations.from", "citations.to"], overrides, str(cit_path))
                first = False
            to_type = str(_field(rec, "citations.to_type", overrides) or "").lower()
            from_type = str(_field(rec, "citations.from_type", overrides) or "").lower()
            if (to_type and "law" not in to_type) or (from_type and "case" not in from_type):
                continue
            to = law_alias.get(str(_field(rec, "citations.to", overrides)))
            if to is not None:
                citing[to].add(str(_field(rec, "citations.from", overrides)))
    else:
        b.note(f"Open Legal Data: {cit_path} missing, L-11 skipped")

    # -- decisions: those citing the selected sections first, then random ones
    cases: dict[str, dict[str, Any]] = {}
    case_alias: dict[str, str] = {}
    if cases_path.exists():
        b.record_input(cases_path)
        wanted = set().union(*citing.values()) if citing else set()
        # The full dump holds hundreds of thousands of decisions, most of which cite a
        # selected book. Keep at most max_cases of each kind in memory (reservoir samples),
        # and only the fields the build uses, so memory stays bounded.
        cited: list[dict[str, Any]] = []
        pool: list[dict[str, Any]] = []
        seen = {"cited": 0, "pool": 0}
        first = True
        for n, rec in enumerate(iter_jsonl(cases_path), 1):
            if first:
                _require(rec, ["cases.id", "cases.file_number", "cases.text"], overrides, str(cases_path))
                first = False
            if n % 50000 == 0:
                print(f"[legal] Open Legal Data: {n} decisions read", flush=True)
            aliases = _aliases(rec, "cases", overrides)
            kind, sample = ("cited", cited) if aliases & wanted else ("pool", pool)
            seen[kind] += 1
            slot = len(sample) if len(sample) < max_cases else rng.randrange(seen[kind])
            if slot >= max_cases:
                continue
            item = {"id": str(_field(rec, "cases.id", overrides)), "aliases": aliases,
                    "rec": {k: _field(rec, f"cases.{k}", overrides)
                            for k in ("text", "court", "file_number", "date", "ecli")}}
            if slot == len(sample):
                sample.append(item)
            else:
                sample[slot] = item
        for item in cited + pool:
            if len(cases) >= max_cases:
                break
            cases.setdefault(item["id"], item)
        for cid, item in cases.items():
            for a in item["aliases"]:
                case_alias[a] = cid
            rec = item["rec"]
            text = _clean(str(rec["text"] or ""))
            court = normalize(str(rec["court"] or ""))
            fn = normalize(str(rec["file_number"] or ""))
            date = str(rec["date"] or "")
            item.update(text=text, court=court, file_number=fn, date=date)
            del item["rec"]
            b.add_doc(Document(
                id=f"old-case-{slugify(cid, 60)}", title=f"{court} {fn} vom {date}".strip(), text=text,
                path=f"{CASE_FOLDER}/{slugify(court, 40)}/{slugify(fn, 40)}.md", lang="de",
                source="openlegaldata", licence="ODbL-1.0", tier="A",
                meta={"court": court, "file_number": fn, "date": date,
                      "ecli": rec["ecli"]}))
        b.note(f"Open Legal Data: {len(cases)} court decisions in the corpus")

    citers = {lid: {case_alias[k] for k in keys if k in case_alias} for lid, keys in citing.items()}
    _l01(b, laws, cases, rng, per_job_cap)
    if citing and cases:
        _l11(b, laws, citers, per_job_cap)


def _law_doc(lid: str) -> str:
    return f"old-law-{slugify(lid, 60)}"


def _case_doc(cid: str) -> str:
    return f"old-case-{slugify(cid, 60)}"


def _l01(b: PackBuild, laws: dict, cases: dict, rng: random.Random, cap: int) -> None:
    params = {"rule": "hit_in_top_k", "k": 3}
    src = ["openlegaldata"]
    ids = sorted(laws)
    rng.shuffle(ids)
    for lid in ids[:cap]:
        l = laws[lid]
        cite = _cite(l["section"], l["book"])
        b.card("L-01", f"old:law:{slugify(lid, 60)}:citation", input={"query": cite, "k": 10},
               gold={"evidence": [{"doc_id": _law_doc(lid)}]}, group=f"old-law:{lid}",
               sources=src, pass_params=params, difficulty={"lang": "de", "form": "citation"})
    # by heading: the lawyer remembers what the section is about, not its number
    by_title: dict[str, list[str]] = defaultdict(list)
    for lid, l in laws.items():
        if l["title"] and not re.fullmatch(r"(§|Art\.?)?\s*[\w.]+", l["title"]):
            by_title[l["title"].lower()].append(lid)
    titled = sorted(lid for lids in by_title.values() for lid in lids)
    rng.shuffle(titled)
    for lid in titled[:cap]:
        l = laws[lid]
        same = by_title[l["title"].lower()]
        b.card("L-01", f"old:law:{slugify(lid, 60)}:heading", input={"query": l["title"], "k": 10},
               gold={"evidence": [{"doc_id": _law_doc(x)} for x in sorted(same)]},
               group=f"old-law:{lid}", sources=src, pass_params=params,
               difficulty={"lang": "de", "form": "heading", "sections_with_this_heading": len(same),
                           "word_overlap": overlap_band(l["title"], l["text"])})
    # by case number: the brief cites "BGH, VIII ZR 123/20"
    cids = sorted(c for c in cases if cases[c].get("file_number"))
    rng.shuffle(cids)
    for cid in cids[:cap]:
        c = cases[cid]
        q = f"{c['court']}, {c['file_number']}".strip(", ")
        b.card("L-01", f"old:case:{slugify(cid, 60)}:file-number", input={"query": q, "k": 10},
               gold={"evidence": [{"doc_id": _case_doc(cid)}]}, group=f"old-case:{cid}",
               sources=src, pass_params=params, difficulty={"lang": "de", "form": "file_number"})


def _l11(b: PackBuild, laws: dict, citers: dict[str, set[str]], cap: int) -> None:
    targets = sorted((lid, sorted(cs)) for lid, cs in citers.items() if 2 <= len(cs) <= 10)
    for lid, inside in targets[:cap]:
        cite = _cite(laws[lid]["section"], laws[lid]["book"])
        b.card("L-11", f"old:law:{slugify(lid, 60)}",
               input={"question": f"Welche Entscheidungen in unserer Sammlung zitieren {cite}?",
                      "citation": cite, "k": 50},
               gold={"documents": [_case_doc(c) for c in inside]}, group=f"old-law:{lid}",
               sources=["openlegaldata"], pass_params={"rule": "exact_set"},
               severity={"missed_decision": "critical", "extra_decision": "major"},
               difficulty={"lang": "de", "decisions": len(inside)})
    b.note(f"Open Legal Data: {len(targets)} sections cited by 2-10 decisions in the corpus (L-11)")
