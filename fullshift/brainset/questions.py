# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Labels and questions of the Brain set, from the L-04 cards of the open splits."""

from __future__ import annotations

import json
import random
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterator

from ..jobcard import read_jobs

LAW_FIELD = "governing_law"
LAW_LABEL = "Governing Law"
OTHER_LAW = "other"
MAX_LIST = 25          # longer lists are not a job a person checks by hand
SEED = 20261215        # the fixed question order, so a sample of the first N is a fair one

# CUAD's clause categories (Hendrycks et al. 2021): (key, CUAD name, what the clause does)
CLAUSES: list[tuple[str, str, str]] = [
    ("change_of_control", "Change Of Control",
     "the clause on what happens if a party undergoes a change of control, merger or acquisition"),
    ("anti_assignment", "Anti-Assignment",
     "the clause that a party may not assign the contract without the other party's consent"),
    ("termination_for_convenience", "Termination For Convenience",
     "the clause allowing a party to terminate without cause, for convenience"),
    ("cap_on_liability", "Cap On Liability", "the clause capping a party's liability or damages"),
    ("uncapped_liability", "Uncapped Liability", "liability excluded from the cap or expressly unlimited"),
    ("non_compete", "Non-Compete", "a restriction on a party competing or operating in a field or territory"),
    ("exclusivity", "Exclusivity", "an exclusive dealing, supply, licence or territory commitment"),
    ("auto_renewal", "Renewal Term", "the contract renews automatically for further terms"),
    ("audit_rights", "Audit Rights", "a party's right to audit or inspect the other party's books or records"),
    ("most_favored_nation", "Most Favored Nation", "most favoured customer or best pricing terms"),
    ("minimum_commitment", "Minimum Commitment", "a minimum purchase, order or volume commitment"),
    ("ip_ownership_assignment", "Ip Ownership Assignment", "intellectual property assigned to a party"),
    ("liquidated_damages", "Liquidated Damages", "liquidated damages or a fixed sum payable on breach"),
    ("insurance", "Insurance", "insurance a party must carry"),
    ("no_solicit_of_employees", "No-Solicit Of Employees", "a ban on soliciting or hiring the other party's staff"),
    ("post_termination_services", "Post-Termination Services", "services or transition support after termination"),
]

JURISDICTIONS = ["Delaware", "New York", "California", "Texas", "Florida", "Illinois", "Massachusetts", "Nevada",
                 "New Jersey", "Pennsylvania", "Washington", "Georgia", "Colorado", "Ohio", "Michigan", "Minnesota",
                 "Virginia", "Utah", "North Carolina", "Maryland", "Connecticut", "Arizona", "Oregon", "Missouri",
                 "Tennessee", "Wisconsin", "Indiana", "England", "Ontario", "British Columbia", "Hong Kong",
                 "Singapore", "Israel", "Germany", "Switzerland", "China", "India", "Japan", "France", "Netherlands"]


def fold(text: str) -> str:
    t = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).lower().split())


def jurisdiction_code(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", fold(name)).strip("_")


LAW_NAMES = {jurisdiction_code(j): j for j in JURISDICTIONS}


def governing_law(quotes: list[str]) -> str | None:
    """The code of the first jurisdiction the quotes name; ``other`` for a law clause naming none of
    the list; None without a quote."""
    if not quotes:
        return None
    text = " " + fold(" ".join(quotes)) + " "
    hits = [(m.start(), j) for j in JURISDICTIONS
            for m in [re.search(r"(?<![a-z])" + re.escape(fold(j)) + r"(?![a-z])", text)] if m]
    return jurisdiction_code(min(hits)[1]) if hits else OTHER_LAW


def sentence_case(name: str) -> str:
    words = re.split(r"([\s\-]+)", name)
    return "".join(w if i == 0 else w.lower() for i, w in enumerate(words)).replace("Ip ", "IP ")


def _cards(built: Path, splits: tuple[str, ...]) -> Iterator[Any]:
    found = [p for p in (built / "jobs" / f"{s}.jsonl" for s in splits) if p.is_file()]
    if not found:
        raise FileNotFoundError(f"no job cards for {', '.join(splits)} under {built / 'jobs'}")
    for p in found:
        yield from read_jobs(p)


def labelled_contracts(built: str | Path, splits: tuple[str, ...] = ("dev",)) -> dict[str, dict[str, Any]]:
    """contract id -> {clause key: bool, governing_law: code | None}, from the L-04 cards."""
    if "sealed" in splits:
        raise ValueError("the sealed split is never used for the Brain set")
    out: dict[str, dict[str, Any]] = {}
    for card in _cards(Path(built), splits):
        if card.job != "L-04" or card.split not in splits:
            continue
        fields = card.gold["fields"]
        row: dict[str, Any] = {key: bool(fields.get(name)) for key, name, _ in CLAUSES}
        row[LAW_FIELD] = governing_law([s["text"] for s in fields.get(LAW_LABEL) or []])
        out[card.input["document"]] = row
    return out


def question_text(where: dict[str, Any]) -> str | None:
    """The question in plain words; None for governing law ``other`` (no plain wording)."""
    clause = next(k for k in where if k != LAW_FIELD)
    name, desc = next((sentence_case(n), d) for k, n, d in CLAUSES if k == clause)
    law = where.get(LAW_FIELD)
    if law == OTHER_LAW:
        return None
    if law:
        return f"Which contracts are governed by the law of {LAW_NAMES.get(law, law)} and contain a {name} clause ({desc})?"
    return f"Which contracts contain a {name} clause ({desc})?"


def question_id(where: dict[str, Any]) -> str:
    clause = next(k for k in where if k != LAW_FIELD)
    return f"bs:{clause}" + (f":{where[LAW_FIELD]}" if where.get(LAW_FIELD) else "")


def list_questions(labels: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every clause kind, and every (law, clause) pair, whose labelled list has 1 to MAX_LIST
    contracts, plus one pair with an empty list per clause kind (the "none in the files" case).
    Questions with governing law ``other`` are left out. Fixed random order (SEED)."""
    qs: list[dict[str, Any]] = []
    laws = sorted({r[LAW_FIELD] for r in labels.values() if r[LAW_FIELD]})

    def add(where, gold):
        text = question_text(where)
        if text:
            qs.append({"id": question_id(where), "where": where, "text": text, "gold": sorted(gold)})

    for key, _, _ in CLAUSES:
        gold = {c for c, r in labels.items() if r[key]}
        if 1 <= len(gold) <= MAX_LIST:
            add({key: True}, gold)
        empty_done = False
        for law in laws:
            gold = {c for c, r in labels.items() if r[key] and r[LAW_FIELD] == law}
            if 1 <= len(gold) <= MAX_LIST or (not gold and not empty_done and law != OTHER_LAW):
                empty_done = empty_done or not gold
                add({LAW_FIELD: law, key: True}, gold)
    random.Random(SEED).shuffle(qs)
    return qs


def write_questions(qs: list[dict[str, Any]], scope: set[str], path: str | Path) -> None:
    """questions.jsonl: id, text, where, gold; the first line lists the contracts in scope."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        f.write(json.dumps({"scope": sorted(scope)}) + "\n")
        for q in qs:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")


def read_questions(path: str | Path) -> tuple[set[str], list[dict[str, Any]]]:
    lines = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    return set(lines[0]["scope"]), lines[1:]
