# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

import json

from fullshift.jobcard import JobCard, Source, json_schema
from fullshift.splits import assign
from fullshift.stats import jobs_for_paired_difference, zero_error_upper_bound


def _card(**kw):
    base = dict(id="L-00:x", pack="legal", job="L-00", track="T1", job_type="lookup",
                real_job="An associate looks something up.", persona="associate",
                input={"query": "q"}, gold={"evidence": [{"doc_id": "d"}]},
                pass_rule="Right document in the top 3.", sources=[Source("ds", "CC-BY-4.0")], group="g")
    base.update(kw)
    return JobCard(**base)


def test_valid_card_has_no_errors():
    assert _card().validate() == []


def test_card_must_be_explainable_and_sourced():
    errors = _card(real_job=" ", sources=[], group="").validate()
    assert any("real_job" in e for e in errors)
    assert any("sources" in e for e in errors)
    assert any("group" in e for e in errors)


def test_card_shape_checked_per_job_type():
    errors = _card(job_type="answer", input={}, gold={}).validate()
    assert "input.question is missing for job_type answer" in errors


def test_card_round_trip():
    c = _card()
    assert JobCard.from_dict(json.loads(json.dumps(c.to_dict()))) == c


def test_schema_is_json():
    assert json_schema()["title"] == "Full Shift job card"


def test_split_assignment_is_stable_and_keyed():
    assert assign("doc-1", b"k1") == assign("doc-1", b"k1")
    groups = [f"g{i}" for i in range(20000)]
    shares = {s: sum(assign(g, b"k1") == s for g in groups) / len(groups)
              for s in ("dev", "validation", "sealed")}
    assert abs(shares["dev"] - 0.4) < 0.02
    assert abs(shares["validation"] - 0.2) < 0.02
    assert abs(shares["sealed"] - 0.4) < 0.02
    differs = sum(assign(g, b"k1") != assign(g, b"k2") for g in groups[:2000])
    assert differs > 500


def test_sample_sizes_match_the_method_document():
    assert jobs_for_paired_difference(0.10, 0.20) == 155
    assert jobs_for_paired_difference(0.10, 0.30, power=0.9) == 312
    assert round(zero_error_upper_bound(300), 3) == 0.01


def test_corpus_ids_and_paths_must_be_unique():
    from fullshift.types import Document
    from fullshift.validate import check_corpus
    docs = [Document(id="a", title="A", text="x", path="/f/a.txt"),
            Document(id="b", title="B", text="y", path="/f/a.txt"),
            Document(id="a", title="A2", text="z", path="/f/c.txt"),
            Document(id="d", title="D", text="w", path="")]
    problems = check_corpus(docs)
    assert any("duplicate path" in p for p in problems)
    assert any("duplicate document id" in p for p in problems)
    assert any("has no path" in p for p in problems)
    assert check_corpus(docs[:1]) == []


def test_response_schema_is_json_and_covers_every_job_type():
    import json
    from pathlib import Path
    from fullshift.jobcard import JOB_TYPES
    schema = json.loads((Path(__file__).parent.parent / "docs" / "response.schema.json").read_text())
    assert set(JOB_TYPES) <= set(schema["$defs"])
    assert {r["if"]["properties"]["job_type"]["const"] for r in schema["allOf"]} == set(JOB_TYPES)
