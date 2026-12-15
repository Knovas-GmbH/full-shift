# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Brain set: labels and questions from SYNTHETIC L-04 cards, scoring, the comparison, the
Azure passage index against a stand-in, the model loop with a scripted model, and the CLI."""

from __future__ import annotations

import json
import re

import pytest

from fullshift import cli
from fullshift.brainset import azure as az
from fullshift.brainset import questions as bq
from fullshift.brainset import score as bs
from fullshift.jobcard import JobCard

CONTRACTS = [
    {"id": "c1", "title": "Supply", "text": "Governed by the laws of New York. Upon a change of control the other party may terminate."},
    {"id": "c2", "title": "Distribution", "text": "Governed by the laws of Delaware. Upon a change of control Supplier may terminate."},
    {"id": "c3", "title": "Service", "text": "Governed by the laws of New York. Liability shall not exceed the fees."},
]
LABELS = {"c1": {"Change Of Control": "x", "Governing Law": "laws of New York"},
          "c2": {"Change Of Control": "x", "Governing Law": "laws of Delaware"},
          "c3": {"Cap On Liability": "x", "Governing Law": "laws of New York"}}


def build(tmp_path, split="dev"):
    built = tmp_path / "built"
    (built / "jobs").mkdir(parents=True)
    with (built / "jobs" / f"{split}.jsonl").open("w") as f:
        for doc, gold in LABELS.items():
            fields = {name: [] for _, name, _ in bq.CLAUSES}
            fields.update({k: [{"text": v, "start": 0, "end": len(v)}] for k, v in gold.items()})
            card = JobCard(id=f"L-04:{doc}", pack="legal", job="L-04", track="T2", job_type="extract_fields",
                           real_job="", persona="", input={"document": doc, "fields": []}, gold={"fields": fields},
                           pass_rule="", group=doc, split=split)
            f.write(json.dumps(card.to_dict()) + "\n")
    with (built / "corpus.jsonl").open("w") as f:
        for d in CONTRACTS:
            f.write(json.dumps({"id": d["id"], "title": d["title"], "path": f"/{d['id']}.txt", "text": d["text"],
                                "lang": "en", "source": "synthetic", "licence": "CC0"}) + "\n")
    return built


class FakeAzure:
    def __init__(self):
        self.rows = {}

    def http(self, method, path, body=None):
        if method in ("PUT", "DELETE"):
            if method == "DELETE":
                self.rows.clear()
            return (201 if method == "PUT" else 204), {}
        if path.endswith("/docs/index"):
            self.rows.update({r["key"]: r for r in body["value"]})
            return 200, {"value": [{"status": True} for _ in body["value"]]}
        if path.endswith("/docs/search"):
            assert body["queryType"] == "semantic" and body["captions"] == "extractive"
            words = set(re.findall(r"\w+", body["search"].lower()))
            hits = [r for r in self.rows.values() if words & set(re.findall(r"\w+", r["content"].lower()))]
            return 200, {"value": [{"doc_id": r["doc_id"], "title": r["title"], "content": r["content"],
                                    "@search.captions": [{"text": r["content"][:100]}]} for r in hits[:body["top"]]]}
        if path.endswith("/docs/$count"):
            return 200, len(self.rows)
        raise AssertionError(f"{method} {path}")


def scripted(system, messages, max_tokens):
    """Searches once with the clause name, then lists every contract whose result names the clause."""
    last = messages[-1]["content"]
    if last.startswith("Question:"):
        return "SEARCH: " + re.search(r"contain a (.+?) clause", last).group(1)
    q = messages[0]["content"].lower()
    cue = "change of control" if "change of control" in q else "shall not exceed"
    law = re.search(r"law of ([a-z ]+?) and", q)
    ids = sorted({m for m, t in re.findall(r"\[(\w+)\] \w+: (.*)", last)
                  if cue in t.lower() and (not law or law.group(1) in t.lower())})
    return "ANSWER: " + json.dumps(ids)


def test_labels_and_questions(tmp_path):
    labels = bq.labelled_contracts(build(tmp_path), ("dev",))
    assert labels["c1"]["change_of_control"] and labels["c1"]["governing_law"] == "new_york"
    qs = bq.list_questions(labels)
    by_id = {q["id"]: q for q in qs}
    assert by_id["bs:change_of_control"]["gold"] == ["c1", "c2"]
    assert by_id["bs:change_of_control:new_york"]["gold"] == ["c1"]
    assert "law of New York" in by_id["bs:change_of_control:new_york"]["text"]
    assert any(not q["gold"] for q in qs)                       # the "none in the files" case
    assert qs == bq.list_questions(labels)                      # fixed order
    with pytest.raises(ValueError):
        bq.labelled_contracts(tmp_path / "built", ("sealed",))


def test_governing_law_and_other():
    assert bq.governing_law(["laws of the State of New York, not Delaware"]) == "new_york"
    assert bq.governing_law(["laws of Ruritania"]) == "other"
    assert bq.governing_law([]) is None
    assert bq.question_text({"governing_law": "other", "change_of_control": True}) is None


def test_scoring_and_compare():
    v = bs.list_verdict({"a", "b"}, {"a"})
    assert (v["exact"], v["threshold"], v["missed"], v["count_exact"]) == (False, False, 1, False)
    qs = [{"id": "q1", "text": "t", "where": {}, "gold": ["a", "b"]}, {"id": "q2", "text": "t", "where": {}, "gold": []}]
    one = bs.score(qs, {"q1": {"contracts": ["a", "b", "zz"], "input_tokens": 100}, "q2": {"contracts": []}}, {"a", "b"}, "one")
    two = bs.score(qs, {"q1": {"contracts": ["a"]}}, {"a", "b"}, "two")
    assert one["summary"]["exact"] == 100.0                     # "zz" is outside the scope
    cmp = bs.compare({"one": one, "two": two})
    assert cmp["questions"] == 1 and cmp["systems"]["two"]["recall"] == 0.5
    assert "Model input tokens per question" in bs.markdown(cmp)


def test_passages_and_azure_loop(tmp_path):
    ps = az.passages(("A sentence is here. " * 300).strip())
    assert len(ps) > 1 and all(len(p) <= az.PASSAGE_CHARS for p in ps)
    fake = FakeAzure()
    idx = az.PassageIndex(endpoint="https://x.search.windows.net", api_key="k", http=fake.http)
    idx.reset()
    assert idx.upsert(CONTRACTS) == 3
    labels = bq.labelled_contracts(build(tmp_path), ("dev",))
    qs = bq.list_questions(labels)
    answers = az.answer_all(qs, scripted, az.AZURE_SYSTEM, idx.tools(), workers=1)
    assert all(a["answered"] and a["calls"] == 1 and a["input_tokens"] > 0 for a in answers)
    res = bs.score(qs, {a["id"]: a for a in answers}, set(labels), "azure")
    assert res["summary"]["exact"] == 100.0


def test_budget_stops_new_questions(tmp_path):
    fake = FakeAzure()
    idx = az.PassageIndex(endpoint="https://x.search.windows.net", api_key="k", http=fake.http)
    idx.reset()
    idx.upsert(CONTRACTS)
    qs = bq.list_questions(bq.labelled_contracts(build(tmp_path), ("dev",)))
    assert len(az.answer_all(qs, scripted, az.AZURE_SYSTEM, idx.tools(), workers=1, max_input_tokens=1)) == 1


def test_tool_error_is_shown_not_raised():
    def boom(_):
        raise RuntimeError("down")
    replies = iter(["SEARCH: x", "ANSWER: []"])
    r = az.ask("q?", lambda s, m, n: next(replies), az.AZURE_SYSTEM, {"SEARCH": boom})
    assert r["answered"] and r["contracts"] == []


def test_cli_questions_score_compare(tmp_path, capsys):
    built, out = build(tmp_path), tmp_path / "out"
    cli.main(["brainset", "questions", "--built", str(built), "--out", str(out), "--splits", "dev"])
    scope, qs = bq.read_questions(out / "questions.jsonl")
    assert scope == {"c1", "c2", "c3"} and qs
    perfect = out / "perfect.jsonl"
    perfect.write_text("".join(json.dumps({"id": q["id"], "contracts": q["gold"]}) + "\n" for q in qs))
    empty = out / "empty.jsonl"
    empty.write_text("".join(json.dumps({"id": q["id"], "contracts": []}) + "\n" for q in qs))
    cli.main(["brainset", "score", "--out", str(out), "--answers", str(perfect), "--name", "Perfect"])
    cli.main(["brainset", "score", "--out", str(out), "--answers", str(empty), "--name", "Nothing"])
    cli.main(["brainset", "compare", "--out", str(out)])
    md = (out / "compare.md").read_text()
    assert "| | Nothing | Perfect |" in md and "| Lists exact (%) | 6.2 | 100.0 |" not in md
