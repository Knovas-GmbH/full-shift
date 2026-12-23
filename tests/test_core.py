# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

import json

import pytest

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


# ---------------------------------------------------------------- sourced_answer (T-CARD-1..3)

def _sourced(**kw):
    gold = kw.pop("gold", {"answerable": True, "evidence": ["DEC-7"], "must_contain": ["Ada"]})
    return _card(job_type="sourced_answer", input=kw.pop("input", {"question": "Who?"}), gold=gold, **kw)


def _shape_problems(card):
    from fullshift.validate import check_card
    return check_card(card, {})


def test_sourced_answer_card_validates():
    assert _shape_problems(_sourced()) == []
    assert _shape_problems(_sourced(gold={"answerable": False, "evidence": ["LIST-1"], "must_not_contain": ["Ada"]})) == []
    assert _shape_problems(_sourced(gold={"answerable": True, "evidence": ["L"], "count": 0})) == []
    assert _shape_problems(_sourced(gold={"answerable": True, "evidence": ["L"], "must_contain": [["a", "b"]],
                                          "members": [{"id": "x", "names": ["X"]}], "non_members": [{"id": "y"}]},
                                    input={"question": "Which?", "k": 10, "kind": "one_read"})) == []


@pytest.mark.parametrize("gold, problem", [
    ({"answerable": True, "must_contain": ["Ada"]}, "evidence is missing"),
    ({"answerable": True, "evidence": [], "must_contain": ["Ada"]}, "evidence"),
    ({"answerable": True, "evidence": ["DEC-7"]}, "nothing to expect"),
    ({"answerable": True, "evidence": ["DEC-7"], "must_contain": ["Ada", ""]}, "must_contain"),
    ({"answerable": True, "evidence": ["DEC-7"], "must_contain": [[]]}, "must_contain"),
    ({"answerable": True, "evidence": ["DEC-7"], "count": "4"}, "count"),
    ({"answerable": True, "evidence": ["DEC-7"], "members": ["x"]}, "members"),
    ({"answerable": True, "evidence": ["DEC-7"], "members": [{"id": "x"}], "non_members": [{"id": "x"}]}, "both"),
    ({"answerable": True, "evidence": ["DEC-7"], "must_contain": ["Ada"], "must_not_contain": ["Ada"]}, "both"),
    ({"answerable": False, "evidence": ["LIST-1"], "must_contain": ["Ada"]}, "without an answer"),
    ({"answerable": "yes", "evidence": ["DEC-7"], "must_contain": ["Ada"]}, "answerable"),
    ({"answerable": True, "evidence": ["DEC-7"], "must_contain": ["Ada"], "non_members": [{"id": "x"}]}, "never scored"),
    ({"answerable": True, "evidence": ["DEC-7"], "must_contain": ["Ada", "->"]}, "can be compared"),
])
def test_sourced_answer_gold_shape_is_checked(gold, problem):
    assert any(problem in e for e in _shape_problems(_sourced(gold=gold))), _shape_problems(_sourced(gold=gold))


@pytest.mark.parametrize("question", ["Who signed the 12 contracts?", "Who signed the twelve contracts?"])
def test_sourced_answer_refuses_a_count_its_question_names(question):
    gold = {"answerable": True, "evidence": ["L"], "count": 12}
    assert any("already names the count" in e for e in _shape_problems(_sourced(gold=gold, input={"question": question})))
    assert _shape_problems(_sourced(gold={**gold, "count": 13}, input={"question": question})) == []


def test_sourced_answer_refuses_an_unknown_field():
    good = {"answerable": True, "evidence": ["DEC-7"], "must_contain": ["Ada"]}
    assert any("gold.must_contains" in e for e in _shape_problems(_sourced(gold={**good, "must_contains": ["B"]})))
    assert any("input.questions" in e for e in _shape_problems(_sourced(input={"question": "Who?", "questions": 1})))
    assert any("rule" in e for e in _shape_problems(_sourced(pass_params={"rule": "nearly"})))


def test_job_card_schema_file_is_current():
    import json
    from pathlib import Path
    from fullshift.jobcard import json_schema
    assert json.loads((Path(__file__).parent.parent / "docs" / "jobcard.schema.json").read_text()) == json_schema()
