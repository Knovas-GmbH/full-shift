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


# ---------------------------------------------------------------- sourced_answer and cost (T-ANS-1..2, T-COST-1..2)

@pytest.fixture
def sourced(tmp_path):
    """A pack whose documents and jobs are three sourced answers: a value, a count and one with nothing to find."""
    from fullshift.jobcard import JobCard, Source, write_jobs
    from fullshift.corpus import write_corpus
    from fullshift.types import Document
    docs = [Document(id="owner", title="Owner", path="/owner.txt", text="Ada Lovelace owns the engine contract."),
            Document(id="list", title="List", path="/list.txt", text="The register holds 7 engine contracts.")]
    golds = {"value": ("Who owns the engine contract?", {"answerable": True, "evidence": ["owner"],
                                                         "must_contain": ["Ada Lovelace"]}),
             "count": ("How many engine contracts are there?", {"answerable": True, "evidence": ["list"], "count": 7}),
             "none": ("Who owns the loom?", {"answerable": False, "evidence": ["list"]})}
    cards = [JobCard(id=f"S:{k}", pack="p", job="S-01", track="T1", job_type="sourced_answer", real_job="x",
                     persona="associate", input={"question": q}, gold=g, pass_rule="x", split="dev",
                     sources=[Source("own", "CC0")], group=k) for k, (q, g) in golds.items()]
    write_corpus(tmp_path / "corpus.jsonl", docs)
    write_jobs(tmp_path / "jobs" / "dev.jsonl", cards)
    return tmp_path


def _scores(built, out):
    cards = load_cards(RunConfig(built=built))
    return score_records(cards, load_records(out / "responses.jsonl"), load_corpus(built / "corpus.jsonl"))


def _simple_run(built, adapter, system=None, **kw):
    cfg = RunConfig(built=built, out=built / "results", concurrency=1, timeout_s=30, ready_poll_s=0.01, **kw)
    return run(cfg, adapter, system, log=lambda m: None)


def test_sourced_answer_has_its_own_response_format(sourced):
    from fullshift.harness.responses import FORMAT_OF, check
    assert FORMAT_OF["sourced_answer"] == "sourced_answer"
    good = {"status": "answered", "text": "x", "sources": ["a"]}
    assert check("sourced_answer", {"job_type": "sourced_answer", "response": good}) == []
    for bad in ({"status": "maybe"}, {"text": None}, {"sources": "a"}, {"sources": [1]}, {"citations": []}):
        assert check("sourced_answer", {"job_type": "sourced_answer", "response": {**good, **bad}})
    assert all(s["pass"] for s in _scores(sourced, _simple_run(sourced, OracleAdapter())))
    assert [s["card_id"] for s in _scores(sourced, _simple_run(sourced, NullAdapter())) if s["pass"]] == ["S:none"]


def test_component_mode_answers_a_sourced_job_from_its_passages(sourced):
    asked = []

    def fake_generate(system, messages, max_tokens):
        content = messages[-1]["content"]
        asked.append((system, content))
        if "loom" in content:
            return '{"not_found": true}'
        number = next(i for i in (1, 2) if f"[{i}]" in content and
                      ("7 engine" if "How many" in content else "Ada") in content.split(f"[{i}]")[1].split("[")[0])
        answer = "There are 7." if "How many" in content else "Ada Lovelace."
        return json.dumps({"answer": answer, "sources": [number, 99]})

    adapter = BM25Adapter()
    out = _simple_run(sourced, adapter, ComponentSystem(adapter, fake_generate), mode="component")
    records = load_records(out / "responses.jsonl")
    assert records["S:value"]["response"]["response"] == {"status": "answered", "text": "Ada Lovelace.", "sources": ["owner"]}
    assert records["S:none"]["response"]["response"]["status"] == "not_found"
    assert len(asked) == 3 and all(s["pass"] for s in _scores(sourced, out))


def test_a_reply_that_is_no_json_is_an_answer_without_sources(sourced):
    adapter = BM25Adapter()
    out = _simple_run(sourced, adapter, ComponentSystem(adapter, lambda *a: "Ada Lovelace, I think."), mode="component")
    r = {s["card_id"]: s for s in _scores(sourced, out)}["S:value"]
    assert r["diagnostics"]["answer_right"] and not r["diagnostics"]["sources_right"]


def test_report_shows_cost_and_calls_per_job_and_run(sourced):
    class Priced(OracleAdapter):
        def run(self, request):
            card = self.cards[request["run_job_id"]]
            usage = {"S:value": {"calls": 3, "cost_chf": 0.30}, "S:count": {"calls": 5, "cost_chf": 0.50}}
            return {**super().run(request), "usage": usage.get(card.id)}

    out = _simple_run(sourced, Priced())
    write_scores(out / "scores.jsonl", _scores(sourced, out))
    rep = write_report(out, load_scores(out / "scores.jsonl"), resamples=10)
    cost = rep["usage"]
    assert cost["jobs_reported"] == 2 and cost["run"] == {"calls": 8, "cost_chf": 0.8}
    assert cost["per_job"]["cost_chf"] == {"mean": 0.4, "median": 0.4, "max": 0.5}
    assert cost["by_job"]["S-01"]["calls"] == 4
    assert cost["jobs"] == {"S:count": {"calls": 5, "cost_chf": 0.5}, "S:value": {"calls": 3, "cost_chf": 0.3}}
    md = (out / "report.md").read_text()
    assert "## Cost and calls" in md and "| CHF | 0.80 |" in md and "2 of 3 jobs" in md


def test_report_without_usage_is_unchanged(sourced):
    out = _simple_run(sourced, OracleAdapter())
    rep = write_report(out, _scores(sourced, out), resamples=10)
    assert "usage" not in rep and "Cost" not in (out / "report.md").read_text()


def test_sealed_report_shows_no_cost_per_job(sourced):
    from fullshift.harness.report import build_report
    rows = [{**s, "usage": {"calls": 1}} for s in _scores(sourced, _simple_run(sourced, OracleAdapter()))]
    usage = build_report(rows, resamples=10, sealed=True)["usage"]
    assert usage["run"] == {"calls": 3} and "jobs" not in usage and "by_job" not in usage


def test_compare_on_the_answer_alone(sourced):
    class NoSource(OracleAdapter):
        def run(self, request):
            r = super().run(request)
            r["response"]["sources"] = []
            return r

    a, b = (_scores(sourced, _simple_run(sourced, x)) for x in (OracleAdapter(), NoSource()))
    assert compare(a, b, resamples=10)["overall"]["only_a"] == 2
    right = compare(a, b, resamples=10, on="answer_right")
    assert right["overall"]["only_a"] == 0 and right["on"] == "answer_right"
    with pytest.raises(ValueError):
        compare(a, b, on="answer_rigth")


def test_an_adapter_that_gives_up_in_time_is_recorded_as_a_timeout(sourced):
    class Slow(NullAdapter):
        def run(self, request):
            raise TimeoutError("own limit of 540 s")

    records = load_records(_simple_run(sourced, Slow()) / "responses.jsonl")
    assert {r["outcome"] for r in records.values()} == {"timeout"}
    assert "own limit" in records["S:none"]["error"]


@pytest.mark.parametrize("text, nothing", [
    ("Dazu habe ich im Brain nichts gefunden.", True), ("Ich finde dazu keinen Eintrag.", True),
    ("Nothing found.", True), ("I could not find any contract for the loom.", True),
    ("Es gibt keine offenen Aufgaben dieser Art.", True), ("There are no such contracts.", True),
    ("Leider liegen mir dazu keine Informationen vor.", True), ("Das ist nicht dokumentiert.", True),
    ("I don't have information about that.", True), ("No information is available.", True),
    ("Not found in the passages.", True),
    ("Ada Lovelace owns it.", False), ("Gefunden: 7 Verträge.", False), ("Der Vertrag endet am 3. Mai.", False),
])
def test_says_not_found(text, nothing):
    from fullshift.harness.grounded import says_not_found
    assert says_not_found(text) is nothing


def test_the_cost_of_a_job_without_an_answer_counts(sourced):
    class Dear(OracleAdapter):
        def run(self, request):
            error = {"S:value": TimeoutError("own limit"), "S:count": RuntimeError("stopped")}.get(
                self.cards[request["run_job_id"]].id)
            if error:
                error.usage = {"calls": 4, "cost_chf": 0.9}
                raise error
            return {**super().run(request), "usage": {"calls": 1, "cost_chf": 0.004}}

    out = _simple_run(sourced, Dear())
    write_scores(out / "scores.jsonl", _scores(sourced, out))
    usage = write_report(out, load_scores(out / "scores.jsonl"), resamples=10)["usage"]
    assert usage["jobs_reported"] == 3 and usage["run"] == {"calls": 9, "cost_chf": 1.804}


def test_a_small_cost_is_not_shown_as_nothing(sourced):
    class Cheap(OracleAdapter):
        def run(self, request):
            return {**super().run(request), "usage": {"cost_chf": 0.004}}

    out = _simple_run(sourced, Cheap())
    write_report(out, _scores(sourced, out), resamples=10)
    assert "| CHF | 0.012 | 0.004 | 0.004 | 0.004 |" in (out / "report.md").read_text()


def test_compare_on_sources_leaves_out_questions_without_an_answer(sourced):
    rows = _scores(sourced, _simple_run(sourced, OracleAdapter()))
    other = {**rows[0], "card_id": "L:1", "job_type": "lookup", "pass": False}
    cmp = compare(rows + [other], rows + [other], resamples=10, on="sources_right")
    assert cmp["overall"]["jobs"] == 2 and cmp["overall"]["pass_rate_a"] == 1.0
    assert compare(rows + [other], rows, resamples=10, on="answer_right")["overall"]["jobs"] == 3


def test_component_mode_reads_sources_written_as_text(sourced):
    from fullshift.harness.grounded import Passage, read_sourced_answer
    ps = [Passage("a", "x"), Passage("b", "y")]
    assert read_sourced_answer('{"answer": "x", "sources": ["2", true, 9]}', ps)["sources"] == ["b"]
    assert read_sourced_answer("Not found in the passages.", ps)["status"] == "not_found"
