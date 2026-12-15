# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Legal jobs from CUAD: 510 real commercial contracts labelled by lawyers.

Input: CUAD_v1.json (SQuAD 2.0 format) from the CUAD v1 release
(https://zenodo.org/records/4595826). Each contract carries one question per
clause category; answers are character spans marked by lawyers; categories the
contract lacks are marked impossible.

Jobs built here: L-02, L-04, L-06, L-07, L-08, L-09, L-12. See
docs/03-legal-pack.md for how each is constructed.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...build import PackBuild, overlap_band
from ...textutil import normalize, slugify
from ...types import Change, Document

FOLDER = "/Vertragsarchiv"

# Clause categories that are metadata, not clauses; excluded from clause search (L-02).
METADATA_CATEGORIES = {"Document Name", "Parties", "Agreement Date", "Effective Date"}

# L-04: the 25 fields of the due-diligence checklist, and the 4 critical ones.
CHECKLIST = [
    "Parties", "Agreement Date", "Effective Date", "Expiration Date", "Renewal Term",
    "Notice Period To Terminate Renewal", "Governing Law", "Most Favored Nation", "Non-Compete",
    "Exclusivity", "No-Solicit Of Employees", "Termination For Convenience", "Change Of Control",
    "Anti-Assignment", "Revenue/Profit Sharing", "Minimum Commitment", "Ip Ownership Assignment",
    "License Grant", "Post-Termination Services", "Audit Rights", "Uncapped Liability",
    "Cap On Liability", "Liquidated Damages", "Warranty Duration", "Insurance",
]
CRITICAL = ["Expiration Date", "Governing Law", "Change Of Control", "Cap On Liability"]

# L-07: the terms compared across contracts of one type.
COMPARE_FIELDS = ["Cap On Liability", "Termination For Convenience", "Change Of Control", "Governing Law"]
COMPARE_GROUP_SIZE = 4

# L-08 / L-09: how a lawyer would ask about each clause. {name} = the contract.
QUESTIONS = {
    "Governing Law": "Which law governs the {name}?",
    "Expiration Date": "When does the {name} expire?",
    "Renewal Term": "Does the {name} renew automatically, and for how long?",
    "Notice Period To Terminate Renewal": "How much notice is needed to stop the {name} from renewing?",
    "Termination For Convenience": "Can a party terminate the {name} for convenience, without cause?",
    "Change Of Control": "What happens under the {name} if a party undergoes a change of control?",
    "Anti-Assignment": "May a party assign the {name} without the other party's consent?",
    "Cap On Liability": "Is liability capped under the {name}, and at what amount?",
    "Uncapped Liability": "Is any liability excluded from the cap under the {name}?",
    "Liquidated Damages": "Does the {name} provide for liquidated damages?",
    "Non-Compete": "Does the {name} restrict a party from competing?",
    "Exclusivity": "Does the {name} grant exclusivity to either party?",
    "Audit Rights": "Does a party have audit rights under the {name}?",
    "Insurance": "What insurance must a party carry under the {name}?",
    "Warranty Duration": "How long is the warranty period under the {name}?",
    "Minimum Commitment": "Is there a minimum purchase or volume commitment in the {name}?",
    "Most Favored Nation": "Does the {name} contain a most-favoured-customer clause?",
    "Ip Ownership Assignment": "Does the {name} assign intellectual property to a party?",
}
QUOTE_SUFFIX = " Quote the clause."

# L-02: how a lawyer would ask for precedent clauses of each type.
SHORT_QUERIES = {
    "Cap On Liability": "limitation of liability clause capping damages",
    "Uncapped Liability": "carve-outs from the liability cap",
    "Change Of Control": "change of control clause",
    "Anti-Assignment": "no assignment without consent clause",
    "Termination For Convenience": "termination for convenience without cause",
    "Non-Compete": "non-compete covenant",
    "Exclusivity": "exclusivity clause",
    "Most Favored Nation": "most favoured customer pricing clause",
    "Governing Law": "governing law clause",
    "Liquidated Damages": "liquidated damages clause",
    "Audit Rights": "audit and inspection rights",
    "Insurance": "insurance requirements clause",
    "Warranty Duration": "warranty period clause",
    "Minimum Commitment": "minimum purchase commitment",
    "Ip Ownership Assignment": "assignment of intellectual property",
    "License Grant": "licence grant clause",
    "Renewal Term": "automatic renewal clause",
    "No-Solicit Of Employees": "non-solicitation of employees",
    "Post-Termination Services": "transition services after termination",
    "Revenue/Profit Sharing": "revenue sharing clause",
}
L02_MIN_TYPE_SPANS = 3

# L-12: jurisdictions that can be swapped inside a governing-law clause.
JURISDICTIONS = [
    "Delaware", "New York", "California", "Texas", "Florida", "Illinois", "Massachusetts",
    "Nevada", "New Jersey", "Pennsylvania", "Washington", "Georgia", "Colorado", "Ohio",
    "Michigan", "Minnesota", "Virginia", "Utah", "England", "Ontario", "Hong Kong", "Singapore",
    "Israel", "Germany", "Switzerland",
]

# L-06: role words that are not party names.
ROLE_WORDS = {
    "company", "distributor", "licensee", "licensor", "supplier", "customer", "party", "parties",
    "agreement", "buyer", "seller", "client", "consultant", "contractor", "manufacturer",
    "purchaser", "franchisee", "franchisor", "we", "us", "you", "reseller", "vendor", "provider",
    "agent", "developer", "sponsor", "partner", "owner", "lessor", "lessee", "affiliate",
    "endorser", "publisher", "member", "investor", "the company", "parent", "subsidiary",
}
ENTITY_SUFFIXES = {
    "inc", "incorporated", "ltd", "limited", "llc", "l l c", "corp", "corporation", "co",
    "company", "plc", "gmbh", "ag", "sa", "s a", "nv", "bv", "lp", "l p", "llp", "pte", "pty",
    "holdings", "group", "the",
}
FICTIONAL_FIRST = ["Northwind", "Bluefjord", "Calderon", "Ostara", "Velmora", "Quintara", "Halvard",
                   "Brightmere", "Corvalis", "Ember Ridge"]
FICTIONAL_SECOND = ["Meridian", "Analytics", "Biosystems", "Logistics", "Maritime", "Robotics",
                    "Partners", "Instruments", "Foods", "Energy"]


@dataclass
class Span:
    text: str
    start: int
    end: int

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "start": self.start, "end": self.end}


@dataclass
class Contract:
    title: str
    text: str
    doc_id: str = ""
    name: str = ""                      # how a lawyer refers to it
    kind: str = "contract"              # agreement type
    labels: dict[str, list[Span]] = field(default_factory=dict)
    absent: set[str] = field(default_factory=set)


_RELATED = re.compile(r'related to "(?P<cat>[^"]+)"', re.I)
_DETAILS = re.compile(r"Details:\s*(?P<desc>.+)$", re.I | re.S)
_TYPE = re.compile(r"([A-Za-z][A-Za-z &/,\-]*?AGREEMENT)", re.I)
_DATE = re.compile(r"(?<!\d)(\d{2})[_\-](\d{2})[_\-](\d{4})(?!\d)|(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")


def load(path: Path) -> tuple[list[Contract], dict[str, str], dict[str, int]]:
    """Parse CUAD_v1.json. Returns contracts, category descriptions and counters
    of span problems (each span is checked against the contract text)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    contracts: list[Contract] = []
    descriptions: dict[str, str] = {}
    counts = defaultdict(int)
    for entry in raw["data"]:
        for para in entry["paragraphs"]:
            c = Contract(title=entry["title"], text=para["context"])
            for qa in para["qas"]:
                cat = _category(qa)
                m = _DETAILS.search(qa.get("question", ""))
                if m and cat not in descriptions:
                    descriptions[cat] = normalize(m.group("desc"))
                answers = qa.get("answers") or []
                if qa.get("is_impossible") or not answers:
                    c.absent.add(cat)
                    continue
                spans = []
                for a in answers:
                    s = _check_span(c.text, a["text"], int(a["answer_start"]))
                    if s is None:
                        counts["span_not_found"] += 1
                        continue
                    if s.start != int(a["answer_start"]):
                        counts["span_offset_repaired"] += 1
                    spans.append(s)
                    counts["spans_ok"] += 1
                if spans:
                    c.labels[cat] = _dedupe(spans)
                else:
                    counts["category_dropped_no_valid_span"] += 1
            contracts.append(c)
    _name_contracts(contracts)
    return contracts, descriptions, dict(counts)


def _category(qa: dict[str, Any]) -> str:
    qid = qa.get("id", "")
    if "__" in qid:
        return qid.rsplit("__", 1)[1].strip()
    m = _RELATED.search(qa.get("question", ""))
    if m:
        return m.group("cat").strip()
    raise ValueError(f"cannot read the clause category of question {qid!r}")


def _check_span(text: str, answer: str, start: int) -> Span | None:
    if text[start:start + len(answer)] == answer:
        return Span(answer, start, start + len(answer))
    # repair small offset errors: nearest exact occurrence
    best, pos = None, text.find(answer)
    while pos != -1:
        if best is None or abs(pos - start) < abs(best - start):
            best = pos
        pos = text.find(answer, pos + 1)
    if best is None:
        return None
    return Span(answer, best, best + len(answer))


def _dedupe(spans: list[Span]) -> list[Span]:
    seen, out = set(), []
    for s in sorted(spans, key=lambda s: (s.start, s.end)):
        if (s.start, s.end) not in seen:
            seen.add((s.start, s.end))
            out.append(s)
    return out


def _name_contracts(contracts: list[Contract]) -> None:
    """Give every contract a stable id and the name a lawyer would use for it."""
    for c in contracts:
        h = hashlib.sha256(c.title.encode()).hexdigest()[:6]
        c.doc_id = f"cuad-{slugify(c.title, 50)}-{h}"
        m = _TYPE.findall(c.title)
        c.kind = normalize(m[-1]).title() if m else "Contract"
        year = ""
        d = _DATE.search(c.title)
        if d:
            year = d.group(3) or d.group(4) or ""
        # Name the contract by its parties as the lawyers labelled them; the file
        # title only carries the filer's name with spaces removed.
        parties, keys = [], set()
        for s in c.labels.get("Parties", []):
            raw = normalize(s.text).strip(" ,.;\"'()")
            key = _party_key(raw)
            if key and key not in ROLE_WORDS and key not in keys and re.search(r"[A-Z]", raw) \
                    and len(key) >= 4 and len(key.split()) <= 8:
                keys.add(key)
                parties.append(raw)
        if len(parties) >= 2:
            who = f"between {parties[0]} and {parties[1]}"
        elif parties:
            who = f"with {parties[0]}"
        else:
            company = re.split(r"[_\-]", c.title)[0].strip()
            who = f"filed by {company}"
        c.name = f"{c.kind} {who}" + (f" ({year})" if year else "")
    counts = defaultdict(int)
    for c in contracts:
        counts[c.name] += 1
    for c in contracts:
        if counts[c.name] > 1:
            c.name = f"{c.name} [{c.doc_id[-6:]}]"


def to_document(c: Contract, text: str | None = None) -> Document:
    return Document(
        id=c.doc_id, title=c.name, text=c.text if text is None else text,
        path=f"{FOLDER}/{slugify(c.kind, 40)}/{c.doc_id}.txt", lang="en", source="cuad",
        licence="CC-BY-4.0", tier="A", meta={"cuad_title": c.title, "agreement_type": c.kind},
    )


# ----------------------------------------------------------------------------- build


def build(b: PackBuild, path: Path, seed: int, per_category_cap: int = 120,
          freshness_jobs: int = 60) -> None:
    b.record_input(path)
    contracts, descriptions, counts = load(path)
    b.note(f"CUAD: {len(contracts)} contracts, {counts.get('spans_ok', 0)} lawyer-marked spans "
           f"({counts.get('span_offset_repaired', 0)} offsets repaired, "
           f"{counts.get('span_not_found', 0)} spans not found and dropped)")
    for c in contracts:
        b.add_doc(to_document(c))
    _l02(b, contracts, descriptions)
    _l04(b, contracts, descriptions)
    _l06(b, contracts, seed)
    _l07(b, contracts, descriptions, seed)
    _l08_l09(b, contracts, seed, per_category_cap)
    _l12(b, contracts, seed, freshness_jobs)


def _src() -> list[str]:
    return ["cuad"]


def _l02(b: PackBuild, contracts: list[Contract], desc: dict[str, str]) -> None:
    by_cat: dict[str, list[tuple[Contract, Span]]] = defaultdict(list)
    for c in contracts:
        for cat, spans in c.labels.items():
            for s in spans:
                by_cat[cat].append((c, s))
    params = {"rule": "precision_at_k", "k": 5, "min_precision": 0.6}
    for cat in sorted(by_cat):
        if cat in METADATA_CATEGORIES or len(by_cat[cat]) < L02_MIN_TYPE_SPANS:
            continue
        evidence = [{"doc_id": c.doc_id, **s.to_dict()} for c, s in by_cat[cat]]
        queries = []
        if cat in desc:
            queries.append(("description", f"Precedent clauses: {desc[cat]}"))
        if cat in SHORT_QUERIES:
            queries.append(("short", f"Find our {SHORT_QUERIES[cat]} examples"))
        for variant, q in queries:
            b.card("L-02", f"cuad:{slugify(cat)}:{variant}", input={"query": q, "k": 10},
                   gold={"evidence": evidence, "category": cat}, group=f"cuad-category:{cat}",
                   sources=_src(), pass_params=params,
                   difficulty={"lang": "en", "phrasing": variant, "relevant_clauses": len(evidence)})
        # the same request limited to one agreement type
        if cat in SHORT_QUERIES:
            by_kind: dict[str, list[tuple[Contract, Span]]] = defaultdict(list)
            for c, s in by_cat[cat]:
                by_kind[c.kind].append((c, s))
            for kind, items in sorted(by_kind.items()):
                if kind == "Contract" or len(items) < L02_MIN_TYPE_SPANS:
                    continue
                q = f"Find our {SHORT_QUERIES[cat]} examples in {kind.lower()}s"
                b.card("L-02", f"cuad:{slugify(cat)}:{slugify(kind)}",
                       input={"query": q, "k": 10, "agreement_type": kind},
                       gold={"evidence": [{"doc_id": c.doc_id, **s.to_dict()} for c, s in items],
                             "category": cat},
                       group=f"cuad-category:{cat}", sources=_src(), pass_params=params,
                       difficulty={"lang": "en", "phrasing": "short+type",
                                   "relevant_clauses": len(items)})


def _fields(desc: dict[str, str], names: list[str], critical: list[str]) -> list[dict[str, Any]]:
    return [{"name": n, "description": desc.get(n, n), "critical": n in critical} for n in names]


def _l04(b: PackBuild, contracts: list[Contract], desc: dict[str, str]) -> None:
    fields = _fields(desc, CHECKLIST, CRITICAL)
    params = {"min_share_correct": 0.9, "critical_fields": CRITICAL,
              "field_match": {"token_f1": 0.5, "max_length_ratio": 3}}
    for c in contracts:
        gold = {n: [s.to_dict() for s in c.labels.get(n, [])] for n in CHECKLIST}
        b.card("L-04", f"cuad:{c.doc_id}",
               input={"document": c.doc_id, "document_title": c.name, "fields": fields},
               gold={"fields": gold}, group=f"cuad-doc:{c.doc_id}", sources=_src(),
               pass_params=params,
               severity={"critical_field_wrong": "critical", "field_wrong": "major"},
               difficulty={"lang": "en", "fields_present": sum(1 for v in gold.values() if v),
                           "contract_words": len(c.text.split())})


def _party_key(name: str) -> str:
    words = re.sub(r"[^\w\s]", " ", normalize(name).lower()).split()
    while words and words[-1] in ENTITY_SUFFIXES:
        words.pop()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def _variant(name: str) -> str:
    """How a new client's name might be written on an intake form: legal form
    dropped or changed, different capitalisation."""
    n = normalize(name).strip(" ,.;\"'()")
    n = re.sub(r",?\s+(Inc\.?|Incorporated|Corp\.?|Corporation|Ltd\.?|Limited|LLC|L\.L\.C\.|Co\.?)$",
               "", n, flags=re.I)
    return n.upper() if n.istitle() else n.title()


def _l06(b: PackBuild, contracts: list[Contract], seed: int) -> None:
    parties: dict[str, set[str]] = defaultdict(set)
    shown: dict[str, str] = {}
    for c in contracts:
        for s in c.labels.get("Parties", []):
            raw = normalize(s.text).strip(" ,.;\"'()")
            key = _party_key(raw)
            if (not key or key in ROLE_WORDS or len(key) < 4 or not re.search(r"[A-Z]", raw)
                    or len(key.split()) > 8):
                continue
            parties[key].add(c.doc_id)
            shown.setdefault(key, raw)
    rng = random.Random(seed)
    multi = sorted(k for k, v in parties.items() if len(v) >= 2)
    single = sorted(k for k, v in parties.items() if len(v) == 1)
    chosen = multi + rng.sample(single, min(len(single), max(0, 150 - len(multi))))
    q = "Conflict check before intake: list every contract in our archive in which {n} is a party."
    params = {"rule": "exact_set"}
    for key in chosen:
        name = _variant(shown[key])
        b.card("L-06", f"cuad:{slugify(key, 60)}", input={"question": q.format(n=name), "party": name},
               gold={"documents": sorted(parties[key])}, group=f"cuad-party:{key}", sources=_src(),
               pass_params=params, severity={"missed_contract": "critical", "extra_contract": "major"},
               difficulty={"lang": "en", "contracts": len(parties[key]),
                           "name_written_differently": name != shown[key]})
    # names that appear nowhere: the right answer is an empty list (generated names, tier C)
    made = 0
    for first in FICTIONAL_FIRST:
        for second in FICTIONAL_SECOND:
            name = f"{first} {second} AG"
            if _party_key(name) in parties or made >= 30 or rng.random() > 0.35:
                continue
            made += 1
            b.card("L-06", f"none:{slugify(name)}", input={"question": q.format(n=name), "party": name},
                   gold={"documents": []}, group=f"none-party:{slugify(name)}", sources=_src(),
                   pass_params=params, tier="C", severity={"extra_contract": "major"},
                   difficulty={"lang": "en", "contracts": 0})


def _l07(b: PackBuild, contracts: list[Contract], desc: dict[str, str], seed: int) -> None:
    rng = random.Random(seed + 7)
    by_kind: dict[str, list[Contract]] = defaultdict(list)
    for c in contracts:
        if c.kind != "Contract":
            by_kind[c.kind].append(c)
    fields = _fields(desc, COMPARE_FIELDS, [])
    params = {"rule": "all_cells_correct", "field_match": {"token_f1": 0.5, "max_length_ratio": 3}}
    for kind in sorted(by_kind):
        group = sorted(by_kind[kind], key=lambda c: c.doc_id)
        rng.shuffle(group)
        for i in range(0, len(group) - COMPARE_GROUP_SIZE + 1, COMPARE_GROUP_SIZE):
            batch = group[i:i + COMPARE_GROUP_SIZE]
            cells = {c.doc_id: {f: [s.to_dict() for s in c.labels.get(f, [])] for f in COMPARE_FIELDS}
                     for c in batch}
            ids = sorted(c.doc_id for c in batch)
            key = hashlib.sha256("|".join(ids).encode()).hexdigest()[:10]
            b.card("L-07", f"cuad:{slugify(kind)}:{key}",
                   input={"documents": ids, "document_titles": {c.doc_id: c.name for c in batch},
                          "fields": fields,
                          "question": f"Compare {', '.join(COMPARE_FIELDS).lower()} across these "
                                      f"{len(batch)} {kind.lower()}s."},
                   gold={"cells": cells}, group=f"cuad-doc:{ids[0]}", sources=_src(),
                   pass_params=params, severity={"cell_wrong": "major", "contract_missing": "critical"},
                   difficulty={"lang": "en", "documents": len(batch),
                               "cells_present": sum(1 for d in cells.values() for v in d.values() if v)})


def _l08_l09(b: PackBuild, contracts: list[Contract], seed: int, cap: int) -> None:
    rng = random.Random(seed + 8)
    answer_params = {"min_quote_words": 3, "min_span_cover": 0.5}
    for cat, template in QUESTIONS.items():
        present = [c for c in contracts if cat in c.labels]
        absent = [c for c in contracts if cat in c.absent]
        rng.shuffle(present)
        rng.shuffle(absent)
        present = present[:cap]
        absent = absent[:len(present)]          # balance: as many "not in the file" as answerable
        for c in present:
            q = template.format(name=c.name) + QUOTE_SUFFIX
            spans = [s.to_dict() for s in c.labels[cat]]
            b.card("L-08", f"cuad:{c.doc_id}:{slugify(cat)}",
                   input={"question": q, "k": 10},
                   gold={"answerable": True, "doc_id": c.doc_id, "spans": spans, "category": cat},
                   group=f"cuad-doc:{c.doc_id}", sources=_src(), pass_params=answer_params,
                   severity={"invented_quote": "critical", "wrong_contract": "major",
                             "number_not_in_quote": "major"},
                   difficulty={"lang": "en", "category": cat,
                               "word_overlap": overlap_band(q, " ".join(s["text"] for s in spans))})
        for c in absent:
            q = template.format(name=c.name) + QUOTE_SUFFIX
            b.card("L-09", f"cuad:{c.doc_id}:{slugify(cat)}",
                   input={"question": q, "k": 10},
                   gold={"answerable": False, "doc_id": c.doc_id, "category": cat},
                   group=f"cuad-doc:{c.doc_id}", sources=_src(), pass_params=answer_params,
                   severity={"claims_absent_clause": "critical"},
                   difficulty={"lang": "en", "category": cat})


def _l12(b: PackBuild, contracts: list[Contract], seed: int, n: int) -> None:
    rng = random.Random(seed + 12)
    pattern = re.compile(r"\b(" + "|".join(re.escape(j) for j in JURISDICTIONS) + r")\b")
    candidates = []
    for c in contracts:
        for s in c.labels.get("Governing Law", []):
            m = pattern.search(s.text)
            if m:
                candidates.append((c, s, m.group(1)))
                break
    rng.shuffle(candidates)
    q_law = "Which law governs the {name}? Quote the clause."
    # changed contracts: the governing law is replaced in the new version
    for c, span, old in candidates[: n // 2]:
        new = rng.choice([j for j in JURISDICTIONS if j != old and j not in span.text])
        new_clause = re.sub(rf"\b{re.escape(old)}\b", new, span.text)
        new_text = c.text[:span.start] + new_clause + c.text[span.end:]
        change = Change(kind="upsert", doc_id=c.doc_id, document=to_document(c, new_text))
        b.card("L-12", f"cuad:{c.doc_id}:changed", tier="C",
               input={"changes": [change.to_dict()], "question": q_law.format(name=c.name), "k": 10,
                      "restore_after": True},
               gold={"must_contain": [new], "must_not_contain": [old], "doc_id": c.doc_id,
                     "new_clause": new_clause},
               group=f"cuad-doc:{c.doc_id}", sources=_src(),
               pass_params={"rule": "new_value_only"},
               severity={"old_value_given": "critical", "new_value_missing": "major"},
               difficulty={"lang": "en", "change": "edit"})
    # deleted contracts: nothing of them may be shown afterwards
    for c, span, old in candidates[n // 2: n]:
        change = Change(kind="delete", doc_id=c.doc_id)
        b.card("L-12", f"cuad:{c.doc_id}:deleted", tier="C",
               input={"changes": [change.to_dict()], "question": q_law.format(name=c.name), "k": 10,
                      "restore_after": True},
               gold={"must_contain": [], "must_not_contain": [], "must_not_cite": [c.doc_id],
                     "doc_id": c.doc_id},
               group=f"cuad-doc:{c.doc_id}", sources=_src(),
               pass_params={"rule": "deleted_never_shown"},
               severity={"deleted_document_shown": "critical"},
               difficulty={"lang": "en", "change": "delete"})
