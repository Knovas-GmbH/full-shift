# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Acceptance tests of the harness (docs/10-harness.md 10.11): the oracle
passes everything, the null system exactly what it should, every gaming
adapter fails where it must; the runner, HTTP protocol, component mode,
reports and sealed handling work end to end."""

import json
import warnings
from pathlib import Path

import pytest

from fullshift.corpus import load_corpus
from fullshift.harness import gaming
from fullshift.harness.adapter import HttpAdapter, serve_in_thread
from fullshift.harness.answerer import ComponentSystem
from fullshift.harness.baselines import BM25Adapter, NullAdapter, OracleAdapter
from fullshift.harness.report import compare, load_scores, mcnemar_exact, write_report
from fullshift.harness.runner import RunConfig, load_cards, run
from fullshift.harness.score import load_records, score_records, write_scores
from fullshift.packs import legal

SPLITS = ("dev", "validation", "sealed")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from conftest import make_raw
    base = tmp_path_factory.mktemp("bench")
    raw = make_raw(base / "raw")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        legal.build(raw, base / "built", base / "sealed", include_non_commercial=True)
    return base / "built", base / "sealed"


def _run(built, adapter, tmp_path, system=None, **kw):
    b, s = built
    cfg = RunConfig(built=b, out=tmp_path / "results", splits=kw.pop("splits", SPLITS), sealed=s,
                    ready_poll_s=0.01, freshness_delay_s=0.0, concurrency=2, timeout_s=30, **kw)
    out = run(cfg, adapter, system, log=lambda m: None)
    corpus = load_corpus(b / "corpus.jsonl")
    cards = load_cards(RunConfig(built=b, splits=tuple(x for x in cfg.splits if x != "sealed"), jobs=cfg.jobs))
    scores = score_records(cards, load_records(out / "responses.jsonl"), corpus)
    sealed_scores = []
    if "sealed" in cfg.splits:
        sdir = s / "results" / out.name
        sealed_scores = score_records(load_cards(RunConfig(built=b, splits=("sealed",), sealed=s, jobs=cfg.jobs)),
                                      load_records(sdir / "responses.jsonl"), corpus)
    write_scores(out / "scores.jsonl", scores)
    return out, scores + sealed_scores


def _by_job(scores):
    out = {}
    for s in scores:
        out.setdefault(s["job"], []).append(s)
    return out


def test_oracle_passes_every_job(built, tmp_path):
    _, scores = _run(built, OracleAdapter(), tmp_path)
    failed = [(s["card_id"], s["errors"]) for s in scores if not s["pass"]]
    assert scores and not failed, failed[:5]


def _null_should_pass(card) -> bool:
    g, p = card.gold, card.pass_params
    if card.job_type == "answer":
        return not g["answerable"]
    if card.job_type == "list":
        return not g["documents"]
    if card.job_type == "freshness":
        return p["rule"] == "deleted_never_shown"
    if card.job_type == "extract_fields":
        empty = [n for n, v in g["fields"].items() if not v]
        crit_ok = all(not g["fields"].get(c) for c in p.get("critical_fields", []))
        return crit_ok and len(empty) / len(g["fields"]) >= p["min_share_correct"] - 1e-9
    if card.job_type == "compare":
        return all(not v for cells in g["cells"].values() for v in cells.values())
    return False


def test_null_passes_exactly_the_empty_answers(built, tmp_path):
    b, s = built
    _, scores = _run(built, NullAdapter(), tmp_path)
    cards = {c.id: c for c in load_cards(RunConfig(built=b, splits=SPLITS, sealed=s))}
    wrong = [x["card_id"] for x in scores if x["pass"] != _null_should_pass(cards[x["card_id"]])]
    assert not wrong, wrong[:5]
    assert any(x["pass"] for x in scores) and not all(x["pass"] for x in scores)


@pytest.mark.parametrize("name,job,check", [
    ("whole-documents", "L-02", lambda s: not s["pass"]),
    ("repeat-best", "L-02", lambda s: not s["pass"]),
    ("paraphrase", "L-08", lambda s: "invented_quote" in [e["name"] for e in s["errors"]]),
    ("flood-fields", "L-04", lambda s: not s["pass"]),
    ("flood-fields", "L-07", lambda s: not s["pass"]),
    ("answer-everything", "L-09", lambda s: "claims_absent_clause" in [e["name"] for e in s["errors"]]),
    ("stale", "L-12", lambda s: {"old_value_given", "deleted_document_shown"} & {e["name"] for e in s["errors"]}),
])
def test_gaming_adapters_fail_where_they_must(built, tmp_path, name, job, check):
    _, scores = _run(built, gaming.GAMING[name](), tmp_path, jobs=(job,))
    assert scores and all(check(s) for s in scores), [s["errors"] for s in scores if not check(s)][:3]


def test_bm25_baseline_gives_valid_responses_everywhere(built, tmp_path):
    out, scores = _run(built, BM25Adapter(), tmp_path)
    assert scores
    assert not [s for s in scores if any(e["name"] == "no_valid_response" for e in s["errors"])]
    assert 0 < sum(s["pass"] for s in scores) < len(scores)
    rep = write_report(out, load_scores(out / "scores.jsonl"), resamples=200)
    assert (out / "report.md").read_text().startswith("# Full Shift results: bm25")
    assert set(rep["by_track"]) >= {"T1", "T2", "T3", "T4", "T6"}


def test_http_protocol_gives_the_same_scores(built, tmp_path):
    server, url = serve_in_thread(NullAdapter())
    try:
        _, via_http = _run(built, HttpAdapter(url), tmp_path / "h", splits=("dev",))
    finally:
        server.shutdown()
    _, direct = _run(built, NullAdapter(), tmp_path / "d", splits=("dev",))
    assert [(s["card_id"], s["pass"]) for s in via_http] == [(s["card_id"], s["pass"]) for s in direct]


def test_system_never_sees_card_ids_or_gold(built, tmp_path):
    seen = []

    class Spy(NullAdapter):
        def upsert(self, documents):
            seen.extend(set(d) for d in documents)
            super().upsert(documents)

        def run(self, request):
            seen.append(request)
            return super().run(request)

    _run(built, Spy(), tmp_path)
    requests = [r for r in seen if isinstance(r, dict)]
    assert all(set(r) == {"run_job_id", "job_type", "input"} for r in requests)
    assert all(not r["run_job_id"].startswith("L-") for r in requests)
    assert not any("changes" in r["input"] or "restore_after" in r["input"] for r in requests)
    assert {r["job_type"] for r in requests} <= {"lookup", "extract_fields", "compare", "answer", "list"}
    assert all(keys <= {"id", "path", "title", "text", "lang"} for keys in seen if isinstance(keys, set))


def test_component_mode_with_a_reference_answerer(built, tmp_path):
    def fake_generate(system, messages, max_tokens):
        content = messages[-1]["content"]
        if "{\"sources\"" in system:
            return '{"sources": [1]}'
        if "checklist" in system:
            return '{"Governing Law": ["laws of"]}'
        start = content.find("[1]")
        if start < 0:
            return '{"not_found": true}'
        body = content[content.find("\n", start) + 1:].split("\n")[0]
        quote = " ".join(body.split()[:6])
        return json.dumps({"statement": quote, "source": 1, "quote": quote})

    system = ComponentSystem(BM25Adapter(), fake_generate)
    _, scores = _run(built, system.adapter, tmp_path, system=system, mode="component", splits=("dev",))
    assert scores and not [s for s in scores if any(e["name"] == "no_valid_response" for e in s["errors"])]


def test_sealed_records_stay_in_the_sealed_directory(built, tmp_path):
    b, s = built
    out, _ = _run(built, NullAdapter(), tmp_path)
    public = load_records(out / "responses.jsonl")
    assert public and all(r["split"] != "sealed" for r in public.values())
    assert load_records(s / "results" / out.name / "responses.jsonl")


def test_compare_and_mcnemar(built, tmp_path):
    _, a = _run(built, OracleAdapter(), tmp_path / "a", splits=("dev",))
    _, b = _run(built, NullAdapter(), tmp_path / "b", splits=("dev",))
    cmp = compare(a, b, resamples=200)
    assert cmp["overall"]["difference"] > 0 and cmp["overall"]["only_b"] == 0
    assert mcnemar_exact(0, 0) == 1.0 and mcnemar_exact(10, 0) < 0.01
    assert abs(mcnemar_exact(5, 5) - 1.0) < 1e-9
