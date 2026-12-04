# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Test fixtures: tiny SYNTHETIC records in the exact formats the builders read.

They are not benchmark data. They only check that builders parse each format
and produce valid job cards with gold spans that match the text.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

CLAUSES = {
    "Governing Law": "This Agreement shall be governed by the laws of the State of {law}.",
    "Cap On Liability": "In no event shall either party's aggregate liability exceed the fees paid in the twelve months before the claim.",
    "Change Of Control": "Either party may terminate this Agreement upon a change of control of the other party.",
    "Termination For Convenience": "Distributor may terminate this Agreement for convenience on ninety days written notice.",
    "Expiration Date": "This Agreement shall expire five years after the Effective Date.",
    "Non-Compete": "During the term Distributor shall not sell competing products in the Territory.",
}
DESCRIPTIONS = {
    "Parties": "The two or more parties who signed the contract",
    "Governing Law": "Which state/country's law governs the interpretation of the contract?",
    "Cap On Liability": "Does the contract include a cap on liability upon the breach of a party's obligation?",
    "Change Of Control": "Does one party have the right to terminate or is consent or notice required upon a change of control?",
    "Termination For Convenience": "Can a party terminate this contract without cause?",
    "Expiration Date": "On what date will the contract's initial term expire?",
    "Non-Compete": "Is there a restriction on the ability of a party to compete with the counterparty?",
    "Insurance": "Is there a requirement for insurance that must be maintained by one party?",
}


def _contract(i: int, company: str, partner: str, law: str, present: list[str]) -> dict:
    parts = [f"DISTRIBUTOR AGREEMENT\nThis Distributor Agreement is made between {company} and {partner}.\n"]
    spans: dict[str, list[tuple[int, str]]] = {"Parties": []}
    text = parts[0]
    for name in (company, partner):
        spans["Parties"].append((text.index(name), name))
    for cat in present:
        clause = CLAUSES[cat].format(law=law)
        start = len(text)
        text += clause + "\n\n"
        spans[cat] = [(start, clause)]
    text += "General provisions. The parties shall cooperate in good faith on every matter. " * 50
    title = f"{company.upper().replace(' ', '').replace(',', '').replace('.', '')}_01_02_200{i}-EX-10.{i}-DISTRIBUTOR AGREEMENT"
    qas = []
    for cat, desc in DESCRIPTIONS.items():
        q = f'Highlight the parts (if any) of this contract related to "{cat}" that should be reviewed by a lawyer. Details: {desc}'
        answers = [{"text": t, "answer_start": s} for s, t in spans.get(cat, [])]
        qas.append({"question": q, "id": f"{title}__{cat}", "answers": answers,
                    "is_impossible": not answers})
    return {"title": title, "paragraphs": [{"context": text, "qas": qas}]}


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    return make_raw(tmp_path / "raw")


def make_raw(raw: Path) -> Path:
    """Synthetic raw data in the exact formats of CUAD, Open Legal Data and BSARD."""
    (raw / "cuad").mkdir(parents=True)
    all_cats = list(CLAUSES)
    data = [
        _contract(1, "Acme Widgets Inc.", "Borealis Trading Ltd.", "Delaware", all_cats),
        _contract(2, "Acme Widgets Inc.", "Cobalt Retail LLC", "New York", all_cats[:4]),
        _contract(3, "Dynamo Tools Corp.", "Eastgate Supply Inc.", "California", all_cats[1:]),
        _contract(4, "Fjord Foods Inc.", "Granite Partners Ltd.", "Texas", ["Governing Law", "Expiration Date"]),
        _contract(5, "Harbor Optics LLC", "Ivory Media Inc.", "Florida", all_cats[:3]),
        _contract(6, "Juniper Labs Inc.", "Keystone Health Ltd.", "Ohio", all_cats),
    ]
    (raw / "cuad" / "CUAD_v1.json").write_text(json.dumps({"version": "test", "data": data}), encoding="utf-8")

    old = raw / "openlegaldata"
    old.mkdir()
    laws = [
        {"id": 1, "slug": "bgb-573c", "book_code": "BGB", "section": "§ 573c", "title": "Fristen der ordentlichen Kündigung",
         "content": "<p>Die Kündigung ist spätestens am dritten Werktag eines Kalendermonats zum Ablauf des übernächsten Monats zulässig.</p>"},
        {"id": 2, "book_code": "BGB", "section": "§ 535", "title": "Inhalt und Hauptpflichten des Mietvertrags",
         "content": "<p>Durch den Mietvertrag wird der Vermieter verpflichtet, dem Mieter den Gebrauch der Mietsache während der Mietzeit zu gewähren.</p>"},
        {"id": 3, "book_code": "HGB", "section": "§ 1", "title": "Istkaufmann",
         "content": "<p>Kaufmann im Sinne dieses Gesetzbuchs ist, wer ein Handelsgewerbe betreibt und dies dauerhaft tut.</p>"},
        {"id": 4, "book_code": "XYZG", "section": "§ 9", "title": "Nicht ausgewählt",
         "content": "<p>Dieses Gesetz gehört nicht zu den ausgewählten Büchern der Kanzlei.</p>"},
    ]
    cases = [{"id": 10 + n, "slug": f"bgh-viii-zr-{100 + n}-20", "file_number": f"VIII ZR {100 + n}/20", "court": {"name": "Bundesgerichtshof"},
              "date": "2021-03-0" + str(n + 1),
              "content": f"<p>Tatbestand. Die Parteien streiten über eine Kündigung nach § 573c BGB, Fall {n}.</p>"}
             for n in range(5)]
    citations = [{"from_type": "case", "from_id": 10 + n, "to_type": "law", "to_id": 1} for n in range(3)]
    citations += [{"from_type": "case", "from_id": 13, "to_type": "law", "to_id": 2}]
    for name, rows in (("laws", laws), ("cases", cases), ("citations", citations)):
        with (old / f"{name}.jsonl").open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    bs = raw / "bsard"
    bs.mkdir()
    with (bs / "corpus.jsonl").open("w", encoding="utf-8") as f:
        for n in range(1, 4):
            f.write(json.dumps({"id": n, "reference": f"Art. {n}, Code civil",
                                "article": f"Le bail est résilié moyennant un préavis de {n} mois."}) + "\n")
    with (bs / "questions.jsonl").open("w", encoding="utf-8") as f:
        f.write(json.dumps({"id": 1, "question": "Quel est le préavis pour résilier mon bail ?",
                            "article_ids": "1,2"}) + "\n")
        f.write(json.dumps({"id": 2, "question": "Question sans article valide", "article_ids": [99]}) + "\n")
        f.write(json.dumps({"id": 3, "question": "Question générée", "article_ids": "3", "_split": "synthetic"}) + "\n")
    return raw
