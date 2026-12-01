# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

import json
from collections import Counter
from pathlib import Path

import pytest

from fullshift.build import load_catalogue
from fullshift.jobcard import read_jobs
from fullshift.packs import legal
from fullshift.packs.legal import cuad
from fullshift.validate import validate_dir


def _build(raw: Path, tmp: Path, **kw):
    out, sealed = tmp / "built", tmp / "sealed"
    with pytest.warns(UserWarning, match="FULLSHIFT_SEAL_KEY"):
        manifest = legal.build(raw, out, sealed, **kw)
    return manifest, out, sealed


def _all_jobs(out: Path, sealed: Path):
    files = list((out / "jobs").glob("*.jsonl")) + [sealed / "jobs.jsonl"]
    return [c for f in files for c in read_jobs(f)]


def test_build_produces_valid_jobs(raw_dir, tmp_path):
    manifest, out, sealed = _build(raw_dir, tmp_path, include_non_commercial=True)
    n, problems = validate_dir(out, sealed)
    assert problems == []
    assert n == manifest["jobs"]["total"] > 0
    jobs = Counter(c.job for c in _all_jobs(out, sealed))
    for job in ["L-01", "L-02", "L-04", "L-06", "L-07", "L-08", "L-09", "L-11", "L-12"]:
        assert jobs[job] > 0, job


def test_every_built_job_is_marked_built_in_catalogue(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path, include_non_commercial=True)
    built = {c.job for c in _all_jobs(out, sealed)}
    cat = load_catalogue("legal")
    assert len(cat) == 14
    assert built == {j for j, e in cat.items() if e["status"] == "built"}


def test_sealed_jobs_only_in_sealed_dir(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path)
    public = [c for f in (out / "jobs").glob("*.jsonl") for c in read_jobs(f)]
    assert all(c.split in ("dev", "validation") for c in public)
    assert all(c.split == "sealed" for c in read_jobs(sealed / "jobs.jsonl"))


def test_groups_never_cross_splits(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path, include_non_commercial=True)
    splits_by_group = {}
    for c in _all_jobs(out, sealed):
        splits_by_group.setdefault(c.group, set()).add(c.split)
    assert all(len(s) == 1 for s in splits_by_group.values())


def test_non_commercial_excluded_by_default(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path)
    assert not any(c.licence_class == "non-commercial" for c in _all_jobs(out, sealed))
    corpus = [json.loads(l) for l in (out / "corpus.jsonl").read_text().splitlines()]
    assert not any(d["source"] == "bsard" for d in corpus)


def test_unselected_law_books_are_left_out(raw_dir, tmp_path):
    _, out, _ = _build(raw_dir, tmp_path)
    ids = {json.loads(l)["id"] for l in (out / "corpus.jsonl").read_text().splitlines()}
    assert "old-law-1" in ids and "old-law-4" not in ids


def test_l11_gold_is_the_citation_graph(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path)
    l11 = [c for c in _all_jobs(out, sealed) if c.job == "L-11"]
    assert len(l11) == 1
    assert l11[0].gold["documents"] == ["old-case-10", "old-case-11", "old-case-12"]
    assert "§ 573c BGB" in l11[0].input["question"]


def test_l12_changed_contract_swaps_only_the_jurisdiction(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path)
    changed = [c for c in _all_jobs(out, sealed) if c.job == "L-12" and c.id.endswith(":changed")]
    assert changed
    for c in changed:
        new_doc = c.input["changes"][0]["document"]
        assert c.gold["must_contain"][0] in new_doc["text"]
        assert c.gold["must_not_contain"][0] not in c.gold["new_clause"]


def test_l06_includes_names_that_appear_nowhere(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path, seed=1)
    l06 = [c for c in _all_jobs(out, sealed) if c.job == "L-06"]
    acme = [c for c in l06 if "acme" in c.id]
    assert acme and len(acme[0].gold["documents"]) == 2
    assert any(c.gold["documents"] == [] and c.tier == "C" for c in l06)


def test_l08_and_l09_are_balanced(raw_dir, tmp_path):
    _, out, sealed = _build(raw_dir, tmp_path)
    jobs = _all_jobs(out, sealed)
    per_cat = Counter((c.job, c.gold["category"]) for c in jobs if c.job in ("L-08", "L-09"))
    for (job, cat), n in per_cat.items():
        if job == "L-09":
            assert n <= per_cat[("L-08", cat)]


def test_cuad_span_offsets_are_repaired(tmp_path):
    data = {"data": [{"title": "X_AGREEMENT", "paragraphs": [{
        "context": "Intro. Governed by Delaware law.",
        "qas": [{"id": "X_AGREEMENT__Governing Law", "question": 'related to "Governing Law" Details: law',
                 "answers": [{"text": "Governed by Delaware law.", "answer_start": 3}],
                 "is_impossible": False}]}]}]}
    p = tmp_path / "c.json"
    p.write_text(json.dumps(data))
    contracts, _, counts = cuad.load(p)
    span = contracts[0].labels["Governing Law"][0]
    assert contracts[0].text[span.start:span.end] == span.text
    assert counts["span_offset_repaired"] == 1


def test_build_is_deterministic(raw_dir, tmp_path):
    _, out1, s1 = _build(raw_dir, tmp_path / "a")
    _, out2, s2 = _build(raw_dir, tmp_path / "b")
    a = sorted(c.id + c.split for c in _all_jobs(out1, s1))
    b = sorted(c.id + c.split for c in _all_jobs(out2, s2))
    assert a == b


def test_l11_accepts_a_slug_keyed_citation_graph(raw_dir, tmp_path):
    rows = [{"source": f"bgh-viii-zr-{100 + n}-20", "target": "bgb-573c"} for n in range(2)]
    (raw_dir / "openlegaldata" / "citations.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    _, out, sealed = _build(raw_dir, tmp_path)
    l11 = [c for c in _all_jobs(out, sealed) if c.job == "L-11"]
    assert len(l11) == 1
    assert l11[0].gold["documents"] == ["old-case-10", "old-case-11"]


def test_bsard_keeps_only_real_citizen_questions(raw_dir, tmp_path):
    manifest, out, sealed = _build(raw_dir, tmp_path, include_non_commercial=True)
    fr = [c for c in _all_jobs(out, sealed) if c.job == "L-01" and c.difficulty.get("lang") == "fr"]
    assert [c.id for c in fr] == ["L-01:bsard:q:1"]
    assert any("synthetic" in n for n in manifest["notes"])
