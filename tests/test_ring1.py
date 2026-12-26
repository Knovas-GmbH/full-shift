# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Ring 1: metrics, German BM25, set builders on SYNTHETIC records in the
source formats, both run profiles, comparison and repeat check."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from fullshift.harness.adapter import load_adapter
from fullshift.ring1 import metrics
from fullshift.ring1.bm25 import Analyzer, Ring1BM25Adapter
from fullshift.ring1.data import RingSet, read_profile, read_set, write_set
from fullshift.ring1 import runner as r1
from fullshift.ring1 import sets as builders
from fullshift import cli

from conftest import make_raw


# ------------------------------------------------------------------ metrics

def test_metrics_by_hand():
    rel = {"a": 1, "b": 1}
    assert metrics.mrr_at(["x", "a", "b"], rel, 10) == 0.5
    assert metrics.recall_at(["x", "a"], rel, 50) == 0.5
    assert metrics.ndcg_at(["a", "b"], rel, 10) == pytest.approx(1.0)
    assert metrics.ndcg_at(["a", "a", "b"], rel, 10) == pytest.approx(1.0)    # repeats count once
    assert metrics.mrr_at([f"x{i}" for i in range(10)] + ["a"], rel, 10) == 0.0


def test_metrics_match_trec_eval():
    pytrec_eval = pytest.importorskip("pytrec_eval")
    rng = random.Random(7)
    docs = [f"d{i}" for i in range(80)]
    qrels, run, ours = {}, {}, {}
    for q in range(40):
        rel = {d: rng.choice([1, 1, 2]) for d in rng.sample(docs, rng.randint(1, 6))}
        ranking = rng.sample(docs, 60)
        qrels[f"q{q}"] = rel
        run[f"q{q}"] = {d: float(100 - i) for i, d in enumerate(ranking)}
        ours[f"q{q}"] = metrics.per_query(ranking, rel)
    ev = pytrec_eval.RelevanceEvaluator(qrels, {"ndcg_cut.10", "recall.50", "recip_rank"})
    res = ev.evaluate(run)
    for q in qrels:
        assert ours[q]["ndcg_at_10"] == pytest.approx(res[q]["ndcg_cut_10"], abs=1e-9)
        assert ours[q]["recall_at_50"] == pytest.approx(res[q]["recall_50"], abs=1e-9)
        # trec_eval's recip_rank is not cut at 10; compare where the first hit is in the top 10
        if ours[q]["mrr_at_10"] > 0:
            assert ours[q]["mrr_at_10"] == pytest.approx(res[q]["recip_rank"], abs=1e-9)


def test_bootstrap_and_paired_difference():
    lo, hi = metrics.bootstrap_interval([0.0, 1.0] * 50)
    assert lo < 0.5 < hi
    d = metrics.paired_difference({"a": 0.0, "b": 0.5}, {"a": 1.0, "b": 0.5, "c": 1.0})
    assert d["queries"] == 2 and d["better"] == 1 and d["worse"] == 0 and d["mean"] == 0.5


# ------------------------------------------------------------------ BM25

def test_german_analyser_stems_and_drops_stop_words():
    pytest.importorskip("snowballstemmer")
    an = Analyzer("de")
    assert an.stemming
    assert an("Die Kündigungen des Mietvertrags") == an("Kündigung Mietvertrag")


def test_bm25_ranks_the_matching_document_first():
    a = Ring1BM25Adapter()
    a.set_languages({"s": "de"})
    a.upsert([{"id": "s--1", "text": "Der Vermieter kündigt den Mietvertrag fristgerecht."},
              {"id": "s--2", "text": "Die Gesellschaft hält ihre Hauptversammlung im Mai ab."}])
    out = a.run({"run_job_id": "x", "job_type": "rank", "input": {"query": "Kündigung des Mietvertrags", "k": 5}})
    assert out["response"]["documents"][0] == "s--1"
    assert a.verify_empty()["ok"] is False
    a.wipe()
    assert a.verify_empty() == {"ok": True, "documents": 0}


def test_builtin_name():
    assert isinstance(load_adapter("ring1-bm25"), Ring1BM25Adapter)


# ------------------------------------------------------------------ synthetic sources

TOPICS_DE = ["Mietrecht", "Arbeitsrecht", "Erbrecht", "Steuerrecht", "Gesellschaftsrecht", "Familienrecht"]
TOPICS_EN = ["Rivers", "Volcanoes", "Bridges", "Comets", "Glaciers", "Deserts", "Forests", "Islands"]


def _qa_records(topics, n_per, split, prefix):
    recs = []
    for t in topics:
        for i in range(n_per):
            ctx = f"{t} Absatz {i}: Dieser Text behandelt {t} und die Regel Nummer {i} zu {t}-Fragen."
            recs.append({"id": f"{prefix}-{t}-{i}", "context": ctx, "question": f"Was gilt bei {t} Regel {i}?",
                         "answers": {"text": [t], "answer_start": [0]}, "_split": split})
    return recs


def make_ring1_raw(root: Path) -> Path:
    raw = root / "ring1"
    gq = raw / "germanquad"
    gq.mkdir(parents=True)
    with (gq / "germanquad.jsonl").open("w", encoding="utf-8") as f:
        for r in _qa_records(TOPICS_DE, 5, "train", "tr") + _qa_records(TOPICS_DE[:3], 2, "test", "te"):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    sq = raw / "squad"
    sq.mkdir()
    def squad(split_topics, tag):
        data = []
        for t in split_topics:
            paras = []
            for i in range(3):
                ctx = f"{t} paragraph {i}. The {t.lower()} fact number {i} is described here in detail."
                paras.append({"context": ctx, "qas": [{"id": f"{tag}-{t}-{i}", "question": f"What is {t.lower()} fact {i}?",
                                                       "answers": [{"text": t, "answer_start": 0}]}]})
            data.append({"title": t, "paragraphs": paras})
        return {"version": "1.1", "data": data}
    (sq / "train-v1.1.json").write_text(json.dumps(squad(TOPICS_EN, "tr")))
    (sq / "dev-v1.1.json").write_text(json.dumps(squad(TOPICS_EN[:4], "dv")))

    lq = raw / "legalquad"
    lq.mkdir()
    with (lq / "corpus.jsonl").open("w", encoding="utf-8") as f:
        for i, t in enumerate(TOPICS_DE):
            f.write(json.dumps({"_id": f"D{i}", "title": "", "text": f"Urteil zum {t}: die Kammer entscheidet über {t}.",
                                "_split": "corpus"}, ensure_ascii=False) + "\n")
    with (lq / "queries.jsonl").open("w", encoding="utf-8") as f:
        for i, t in enumerate(TOPICS_DE):
            f.write(json.dumps({"_id": f"Q{i}", "text": f"Wie entscheidet die Kammer im {t}?", "_split": "queries"},
                               ensure_ascii=False) + "\n")
    with (lq / "qrels.jsonl").open("w", encoding="utf-8") as f:
        for i in range(len(TOPICS_DE)):
            f.write(json.dumps({"query-id": f"Q{i}", "corpus-id": f"D{i}", "score": 1, "_split": "test"}) + "\n")

    make_raw(root / "legal")
    (raw / "cuad").mkdir()
    (raw / "cuad" / "CUAD_v1.json").write_text((root / "legal" / "cuad" / "CUAD_v1.json").read_text())
    return raw


@pytest.fixture
def ring1_raw(tmp_path):
    return make_ring1_raw(tmp_path)


def test_germanquad_profiles(ring1_raw):
    out = builders.build_germanquad(ring1_raw / "germanquad", internal_queries=10, internal_distractors=5)
    pub, inn = out["public"], out["internal"]
    assert len(pub.queries) == 6 and len(pub.corpus) == 6
    assert any("2204" in w for w in pub.meta["warnings"])          # synthetic count differs from the paper
    assert set(inn.queries).isdisjoint(pub.queries)                # internal never uses test questions
    assert len(inn.queries) == 10 and len(inn.corpus) == 15
    for q, rel in inn.qrels.items():
        assert set(rel) <= set(inn.corpus)


def test_squad_profiles(ring1_raw):
    out = builders.build_squad(ring1_raw / "squad", internal_articles=2, internal_queries=4, public_queries=5)
    assert len(out["public"].queries) == 5 and len(out["public"].corpus) == 12
    assert len(out["internal"].corpus) == 6 and len(out["internal"].queries) == 4
    assert all(q.startswith("tr-") for q in out["internal"].queries)


def test_legalquad_dev_slice_overlap_is_recorded(ring1_raw):
    out = builders.build_legalquad(ring1_raw / "legalquad")
    assert len(out["public"].queries) == 6
    assert len(out["internal"].queries) == round(6 * 0.4)
    assert set(out["internal"].queries) <= set(out["public"].queries)
    assert "internal dev slice" in out["public"].meta["overlap"]


def test_cuad_contract_finding(ring1_raw):
    out = builders.build_cuad_contracts(ring1_raw / "cuad" / "CUAD_v1.json", internal_contracts=2,
                                        public_contracts=4, min_share=0.0, max_share=0.7)
    pub, inn = out["public"], out["internal"]
    assert set(pub.corpus).isdisjoint(inn.corpus)
    assert pub.queries and all("::" in q for q in pub.queries)
    assert not any(q.startswith("parties") for q in pub.queries)    # metadata categories excluded
    for q, rel in pub.qrels.items():
        assert rel and set(rel) <= set(pub.corpus)
    # Governing Law is in 5 of 6 contracts, outside the 0..70 % window; Non-Compete (3 of 6) is in
    assert "governing-law::short" not in pub.queries
    assert "non-compete::short" in pub.queries or "non-compete::short" in inn.queries


def test_budget_is_enforced():
    s = RingSet("big", "internal", "en", {"d": {"text": "x" * 101}}, {"q": "x"}, {"q": {"d": 1}})
    with pytest.raises(SystemExit):
        builders.check_budget([s], budget=100)
    assert builders.check_budget([s], budget=200) == 101


def test_write_and_read_round_trip(tmp_path):
    s = RingSet("t", "public", "de", {"1": {"text": "eins"}}, {"q": "eins?", "n": "nichts"}, {"q": {"1": 2}},
                {"source": "x"})
    d = write_set(s, tmp_path)
    back = read_set(d)
    assert back.qrels == {"q": {"1": 2}} and back.queries == s.queries
    assert back.fingerprint() == s.fingerprint() == back.meta["fingerprint"]
    assert back.unjudged_queries() == ["n"]


# ------------------------------------------------------------------ runner

@pytest.fixture
def built(ring1_raw, tmp_path):
    root = tmp_path / "built"
    cli.main(["ring1", "build", "--raw", str(ring1_raw), "--out", str(root), "--sets", "germanquad,squad,legalquad"])
    return root


def test_internal_run_compare_and_repeat_check(built, tmp_path):
    out = tmp_path / "results"
    a = r1.run(r1.Ring1Config(root=built, profile="internal", out=out, ready_poll_s=0.01), Ring1BM25Adapter(), log=lambda m: None)
    b = r1.run(r1.Ring1Config(root=built, profile="internal", out=out, ready_poll_s=0.01, previous=a),
               Ring1BM25Adapter(), log=lambda m: None)
    m = json.loads((a / "metrics.json").read_text())
    assert set(m["sets"]) == {"germanquad", "squad", "legalquad"}
    for e in m["sets"].values():
        assert e["queries"] > 0 and e["errors"] == 0
        assert 0 < e["metrics"]["recall_at_50"]["mean"] <= 1
    run = json.loads((a / "run.json").read_text())
    assert run["profile"] == "internal" and run["publishable"] is False and run["job_type"] == "rank"
    cmp_ = json.loads((b / "compare.json").read_text())
    assert cmp_["sets"]["squad"]["ndcg_at_10"]["mean"] == 0
    assert "Not for publication" in (a / "report.md").read_text()
    assert r1.repeat_check(a, b)["stable"] is True


class _Leaky(Ring1BM25Adapter):
    """Pretends to wipe but keeps everything."""
    def wipe(self):
        return {"ok": True}


class _NoCheck(Ring1BM25Adapter):
    verify_empty = None


def test_public_run_wipes_and_checks_per_set(built, tmp_path):
    out = r1.run(r1.Ring1Config(root=built, profile="public", out=tmp_path / "r", ready_poll_s=0.01),
                 Ring1BM25Adapter(), log=lambda m: None)
    run = json.loads((out / "run.json").read_text())
    wipes = [e for e in run["events"] if e["event"] == "wipe"]
    assert [w["set"] for w in wipes] == ["germanquad", "legalquad", "squad"]
    assert all(w["empty"]["ok"] for w in wipes)
    assert run["publishable"] is True and run["verified_empty"] is True
    assert "overlap" in run["sets"]["legalquad"]
    assert "not publishable" not in (out / "report.md").read_text()


def test_public_run_refuses_a_system_that_is_not_empty(built, tmp_path):
    with pytest.raises(r1.EmptyCheckFailed):
        r1.run(r1.Ring1Config(root=built, profile="public", out=tmp_path / "r", ready_poll_s=0.01),
               _Leaky(), log=lambda m: None)


def test_public_run_without_empty_check_is_unverified(built, tmp_path):
    out = r1.run(r1.Ring1Config(root=built, profile="public", out=tmp_path / "r", ready_poll_s=0.01,
                                sets=("squad",)), _NoCheck(), log=lambda m: None)
    run = json.loads((out / "run.json").read_text())
    assert run["publishable"] is False
    assert "not publishable" in (out / "report.md").read_text()


def test_lookup_fallback_maps_passages_to_documents(built, tmp_path):
    class LookupOnly(Ring1BM25Adapter):
        def info(self):
            return {**super().info(), "job_types": ["lookup"]}
        def run(self, request):
            docs = super().run({**request, "job_type": "rank"})["response"]["documents"]
            # two passages of the same document: the document counts once
            return {"job_type": "lookup", "response": {"passages": [{"doc_id": d, "text": "..."} for d in docs for _ in (0, 1)]}}
    out = r1.run(r1.Ring1Config(root=built, profile="internal", out=tmp_path / "r", ready_poll_s=0.01, sets=("squad",)),
                 LookupOnly(), log=lambda m: None)
    rows = [json.loads(l) for l in (out / "rankings.jsonl").read_text().splitlines()]
    assert all(len(r["ranking"]) == len(set(r["ranking"])) for r in rows)
    assert json.loads((out / "run.json").read_text())["job_type"] == "lookup"


def test_internal_run_drops_documents_of_other_sets(built, tmp_path):
    out = r1.run(r1.Ring1Config(root=built, profile="internal", out=tmp_path / "r", ready_poll_s=0.01),
                 Ring1BM25Adapter(), log=lambda m: None)
    rows = [json.loads(l) for l in (out / "rankings.jsonl").read_text().splitlines()]
    sets = {s.name: s for s in read_profile(built, "internal")}
    for r in rows:
        assert set(r["ranking"]) <= set(sets[r["set"]].corpus)


def test_errors_are_recorded_not_fatal(built, tmp_path):
    class Flaky(Ring1BM25Adapter):
        def run(self, request):
            if request["input"]["query"].endswith("1?"):
                raise TimeoutError("slow")
            return super().run(request)
    out = r1.run(r1.Ring1Config(root=built, profile="internal", out=tmp_path / "r", ready_poll_s=0.01, sets=("squad",)),
                 Flaky(), log=lambda m: None)
    m = json.loads((out / "metrics.json").read_text())
    assert m["sets"]["squad"]["errors"] > 0


def test_report_with_references(built, tmp_path):
    out = r1.run(r1.Ring1Config(root=built, profile="internal", out=tmp_path / "r", ready_poll_s=0.01, sets=("squad",)),
                 Ring1BM25Adapter(), log=lambda m: None)
    refs = tmp_path / "refs.json"
    refs.write_text(json.dumps({"squad": [{"system": "BM25 (paper X)", "metric": "ndcg_at_10", "value": 0.5,
                                           "source": "paper X, table 2"}]}))
    cli.main(["ring1", "report", str(out), "--references", str(refs)])
    assert "paper X, table 2" in (out / "report.md").read_text()


def test_query_groups_are_reported(tmp_path):
    s = RingSet("grp", "internal", "de", {"1": {"text": "Mietvertrag Kündigung"}, "2": {"text": "Erbschaft Testament"}},
                {"a": "Kündigung", "b": "Testament", "n": "nichts da"}, {"a": {"1": 2}, "b": {"2": 1}},
                {"query_groups": {"a": "miete", "b": "erbe", "n": "negative"}})
    write_set(s, tmp_path / "b")
    out = r1.run(r1.Ring1Config(root=tmp_path / "b", profile="internal", out=tmp_path / "r", ready_poll_s=0.01),
                 Ring1BM25Adapter(), log=lambda m: None)
    m = json.loads((out / "metrics.json").read_text())["sets"]["grp"]
    assert set(m["groups"]) == {"miete", "erbe"} and m["no_answer_queries"]["queries"] == 1
    assert "grp by query group" in (out / "report.md").read_text()

# ------------------------------------------------------------------ sets that bring their own titles

def _own(meta=None):
    corpus = {"1": {"text": "Mietvertrag Kündigung", "title": "Vertrag_12.pdf", "path": "/Mandanten/A/Vertrag_12.pdf"},
              "2": {"text": "Erbschaft Testament", "title": "Vertrag_14.pdf", "path": "/Mandanten/A/Vertrag_14.pdf"}}
    return RingSet("own", "internal", "de", corpus, {"a": "Kündigung"}, {"a": {"1": 1}},
                   {"own_titles": True, "in_mean": False} if meta is None else meta)


def test_only_a_set_that_says_so_passes_its_own_titles_and_paths(tmp_path):
    own = read_set(write_set(_own(), tmp_path))
    assert own.documents()[0] == {"id": "own--1", "title": "Vertrag_12.pdf", "path": "/Mandanten/A/Vertrag_12.pdf",
                                  "text": "Mietvertrag Kündigung"}
    # Another set keeps its neutral titles, whatever its corpus file holds: byte for byte as before.
    plain = read_set(write_set(_own({}), tmp_path / "plain"))
    assert json.dumps(plain.documents()) == json.dumps(
        [{"id": f"own--{i}", "title": f"own--{i}", "path": f"/ring1/own/{i}.txt", "text": _own().corpus[i]["text"]}
         for i in ("1", "2")])


def test_a_set_with_own_titles_needs_a_title_and_a_path_for_every_document():
    s = _own()
    del s.corpus["2"]["path"]
    with pytest.raises(SystemExit, match="own--2"):
        s.documents()


def test_own_titles_and_paths_are_part_of_the_fingerprint():
    s, renamed = _own(), _own()
    renamed.corpus["2"]["title"] = "Vertrag_16.pdf"
    assert s.fingerprint() != renamed.fingerprint()
    plain, plain_renamed = _own({}), _own({})
    plain_renamed.corpus["2"]["title"] = "Vertrag_16.pdf"
    assert plain.fingerprint() == plain_renamed.fingerprint() == "b7d22dc84e29a875"


def test_a_flagged_set_is_reported_and_left_out_of_the_mean(tmp_path):
    other = RingSet("other", "internal", "de", {"1": {"text": "Mietvertrag Kündigung"}, "2": {"text": "Erbschaft"}},
                    {"a": "Kündigung", "b": "Volcano"}, {"a": {"1": 1}, "b": {"2": 1}})
    for name, s in (("own", _own()), ("other", other)):
        write_set(s, tmp_path / "b")

    def run(sets, out):
        d = r1.run(r1.Ring1Config(root=tmp_path / "b", profile="internal", out=tmp_path / out, sets=sets,
                                  ready_poll_s=0.01), Ring1BM25Adapter(), log=lambda m: None)
        return json.loads((d / "metrics.json").read_text()), (d / "report.md").read_text()

    both, report = run((), "both")
    alone, alone_report = run(("other",), "alone")
    assert both["sets"]["own"]["metrics"]["ndcg_at_10"]["mean"] == 1.0
    assert both["sets"]["own"]["in_mean"] is False and "in_mean" not in both["sets"]["other"]
    assert both["macro_mean"] == alone["macro_mean"] and both["macro_mean"]["ndcg_at_10"] < 1.0
    assert "own: not part of the mean of sets." in report
    assert "not part of the mean of sets" not in alone_report
    only, _ = run(("own",), "only")
    assert only["macro_mean"] == {}


# ------------------------------------------------------------------ the server's own timings

class TimedAdapter(Ring1BM25Adapter):
    """Reports 1, 2, 3 ... ms for a step; every second query leaves the step's time out."""
    calls = 0

    def run(self, request):
        type(self).calls += 1
        out = super().run(request)
        ms = {"search": 10.0 * type(self).calls}
        if type(self).calls % 2:
            ms["step"] = float(type(self).calls)
        return {**out, "trace": {"server_ms": ms}}


def test_server_timings_are_summed_up_over_the_run(tmp_path):
    TimedAdapter.calls = 0
    queries = {f"q{i:02d}": "Kündigung" for i in range(20)}
    write_set(RingSet("t", "internal", "de", {"1": {"text": "Kündigung"}}, queries, {q: {"1": 1} for q in queries}),
              tmp_path / "b")
    lines = []
    out = r1.run(r1.Ring1Config(root=tmp_path / "b", profile="internal", out=tmp_path / "r", concurrency=1,
                                ready_poll_s=0.01), TimedAdapter(), log=lines.append)
    timings = json.loads((out / "metrics.json").read_text())["server_ms"]
    assert timings["search"] == {"queries": 20, "p50": 110.0, "p95": 200.0, "max": 200.0}
    assert timings["step"] == {"queries": 10, "p50": 11.0, "p95": 19.0, "max": 19.0}
    assert "| step | 10 | 11.0 | 19.0 | 19.0 |" in (out / "report.md").read_text()
    assert any("step" in line and "p95 19.0" in line for line in lines)


def test_without_server_timings_nothing_is_added(built, tmp_path):
    out = r1.run(r1.Ring1Config(root=built, profile="internal", out=tmp_path / "r", ready_poll_s=0.01),
                 Ring1BM25Adapter(), log=lambda m: None)
    assert "server_ms" not in json.loads((out / "metrics.json").read_text())
    assert "Server timings" not in (out / "report.md").read_text()



def test_query_half_is_fixed_and_splits_roughly_evenly():
    import hashlib
    ids = [f"q{i}" for i in range(2000)]
    halves = [r1.query_half(q) for q in ids]
    assert set(halves) == {"tuning", "check"}
    assert 900 < halves.count("tuning") < 1100
    for q in ids[:50]:            # the rule itself: first byte of sha256(query id) even is tuning
        assert (r1.query_half(q) == "tuning") == (hashlib.sha256(q.encode()).digest()[0] % 2 == 0)


class _Scored(Ring1BM25Adapter):
    """Reports its own per-document numbers in the trace, as a system may."""
    def run(self, request):
        out = super().run(request)
        out["trace"] = {"scores": [{"doc": d, "final_score": 1.0 / (i + 1)}
                                   for i, d in enumerate(out["response"]["documents"])] + [{"no": "doc"}]}
        return out


def test_scores_and_latency_are_stored_and_reported(built, tmp_path):
    out = r1.run(r1.Ring1Config(root=built, profile="internal", out=tmp_path / "r", ready_poll_s=0.01,
                                sets=("squad",), label="overrides: distance 0.7"), _Scored(), log=lambda m: None)
    rows = [json.loads(l) for l in (out / "rankings.jsonl").read_text().splitlines()]
    hit = next(r for r in rows if r["ranking"])
    assert [x["doc"] for x in hit["scores"]] == hit["ranking"]          # local ids, aligned with the ranking
    assert hit["scores"][0]["final_score"] == 1.0 and "latency_ms" in hit
    m = json.loads((out / "metrics.json").read_text())
    assert {"p50", "p95"} <= set(m["latency_ms"]) and {"p50", "p95"} <= set(m["sets"]["squad"]["latency_ms"])
    md = (out / "report.md").read_text()
    assert "p95 ms" in md and "Query time over all queries" in md and "overrides: distance 0.7" in md


def test_compare_shows_all_queries_both_halves_and_query_times(built, tmp_path, capsys):
    out = tmp_path / "results"
    a = r1.run(r1.Ring1Config(root=built, profile="internal", out=out, ready_poll_s=0.01), Ring1BM25Adapter(),
               log=lambda m: None)

    class Worse(Ring1BM25Adapter):            # the right document never first on the check half
        def run(self, request):
            res = super().run(request)
            qid = request["run_job_id"].split("-", 2)[2]
            if r1.query_half(qid) == "check":
                res["response"]["documents"] = list(reversed(res["response"]["documents"]))
            return res
    b = r1.run(r1.Ring1Config(root=built, profile="internal", out=out, ready_poll_s=0.01, previous=a), Worse(),
               log=lambda m: None)
    cmp_ = r1.compare_runs(a, b, resamples=200)
    assert set(cmp_["halves"]) == {"tuning", "check"}
    for name in cmp_["sets"]:
        tun = cmp_["halves"]["tuning"]["sets"][name]["ndcg_at_10"]      # None: no query of the set in that half
        chk = cmp_["halves"]["check"]["sets"][name]["ndcg_at_10"]
        assert tun is None or (tun["mean"] == 0 and tun["worse"] == 0)
        n = sum(x["queries"] for x in (tun, chk) if x)
        assert n == cmp_["sets"][name]["ndcg_at_10"]["queries"]
    assert cmp_["halves"]["check"]["all"]["ndcg_at_10"]["mean"] < 0
    assert cmp_["all"]["ndcg_at_10"]["queries"] == sum(v["ndcg_at_10"]["queries"] for v in cmp_["sets"].values())
    assert {"p50", "p95"} <= set(cmp_["latency_ms"]["a"])
    md = (b / "report.md").read_text()
    assert "### Tuning half" in md and "### Check half" in md and "**all sets**" in md and "p50 / p95" in md
    cli.main(["ring1", "compare", str(a), str(b)])
    printed = capsys.readouterr().out
    assert "### Check half" in printed and "Query time" in printed
    cli.main(["ring1", "compare", str(a), str(b), "--json"])
    assert json.loads(capsys.readouterr().out)["halves"]["check"]["all"]


def test_a_flagged_set_is_compared_but_left_out_of_all_sets(tmp_path):
    texts = {"1": {"text": "Mietvertrag Kündigung"}, "2": {"text": "Erbschaft"}}
    for name in ("other", "third"):
        write_set(RingSet(name, "internal", "de", texts, {"a": "Kündigung"}, {"a": {"1": 1}}), tmp_path / "b")
    write_set(_own(), tmp_path / "b")

    def compared(sets):
        d = r1.run(r1.Ring1Config(root=tmp_path / "b", profile="internal", out=tmp_path / "r", sets=sets,
                                  ready_poll_s=0.01), Ring1BM25Adapter(), log=lambda m: None)
        c = r1.compare_runs(d, d, resamples=50)
        return c, r1.compare_markdown(c)

    c, md = compared(())
    assert set(c["sets"]) == {"other", "own", "third"} and c["not_in_all"] == ["own"]
    assert c["all"]["ndcg_at_10"]["queries"] == 2
    assert "**all sets**" in md.split("###")[1] and "- own: not part of **all sets**." in md
    c, md = compared(("other", "own"))
    assert c["all"]["ndcg_at_10"]["queries"] == 1 and "| **all sets** |" not in md
    c, md = compared(("other", "third"))
    assert "not_in_all" not in c and "not part of" not in md


def test_public_comparison_has_no_halves(built, tmp_path):
    a = r1.run(r1.Ring1Config(root=built, profile="public", out=tmp_path / "r", ready_poll_s=0.01, sets=("squad",)),
               Ring1BM25Adapter(), log=lambda m: None)
    cmp_ = r1.compare_runs(a, a, resamples=50)
    assert "halves" not in cmp_ and "Tuning half" not in r1.compare_markdown(cmp_)

# ---------------------------------------------------------------- Azure AI Search adapter

from fullshift.ring1 import azure_search as az


class FakeAzure:
    """An in-memory Azure AI Search: indexes, $count, docs/index and docs/search (term overlap)."""

    def __init__(self, throttle_first: int = 0):
        self.indexes: dict[str, dict[str, dict]] = {}
        self.definitions: dict[str, dict] = {}
        self.searches: list[dict] = []
        self.throttle = throttle_first

    def __call__(self, method, path, body=None):
        if self.throttle:
            self.throttle -= 1
            return 503, None
        parts = path.strip("/").split("/")
        name = parts[1]
        if method == "PUT":
            self.definitions[name] = body
            self.indexes[name] = {}
            return 201, body
        if method == "DELETE":
            return (204 if self.indexes.pop(name, None) is not None else 404), None
        if name not in self.indexes:
            return 404, None
        docs = self.indexes[name]
        if parts[-1] == "$count":
            return 200, str(len(docs))
        if parts[-1] == "index":
            out = []
            fields = {f["name"]: f for f in self.definitions[name]["fields"]}
            for r in body["value"]:
                too_long = [f for f, v in r.items() if f in fields and isinstance(v, str)
                            and len(v.encode()) > 32766 and fields[f].get("filterable", True)]
                if too_long:                       # Azure: one term above 32,766 bytes
                    out.append({"key": r["key"], "status": False, "errorMessage": "term too large"})
                    continue
                if r["@search.action"] == "delete":
                    docs.pop(r["key"], None)
                else:
                    docs[r["key"]] = r
                out.append({"key": r["key"], "status": True})
            return 200, {"value": out}
        if parts[-1] == "search":
            self.searches.append(body)
            terms = set(body["search"].lower().split())
            def score(r):
                text = " ".join(str(r.get(f, "")) for f in ("content_de", "content_en")).lower().split()
                return sum(1 for t in text if t in terms)
            hits = sorted((d for d in docs.values() if score(d) > 0), key=lambda d: (-score(d), d["doc_id"]))
            return 200, {"value": [{"doc_id": d["doc_id"]} for d in hits[: body["top"]]]}
        return 400, None


def _azure(fake, mode="semantic"):
    return az.AzureSearchAdapter("https://x.search.windows.net", "secret-key", index="t", mode=mode, http=fake)


def test_azure_keys_are_valid_and_unique():
    ids = ["squad--Doc 1/ä?", "squad--doc-1", "cuad--a.b"]
    keys = [az.doc_key(i) for i in ids]
    assert len(set(keys)) == 3
    assert all(set(k) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=") for k in keys)


def test_azure_index_and_query_shape():
    d = az.index_definition("t")
    fields = {f["name"]: f for f in d["fields"]}
    assert fields["key"]["key"] and fields["content_de"]["analyzer"] == "de.microsoft"
    assert d["semantic"]["configurations"][0]["name"] == "default"
    assert az.search_body("q", 50, "semantic")["queryType"] == "semantic"
    assert az.search_body("q", 50, "bm25")["queryType"] == "simple"
    assert "filter" not in az.search_body("q", 50, "semantic")       # one index, no per-set help


def test_azure_puts_each_document_in_its_language_field_and_retries_throttling(monkeypatch):
    monkeypatch.setattr(az.time, "sleep", lambda s: None)
    fake = FakeAzure(throttle_first=2)
    a = _azure(fake)
    a.set_languages({"germanquad": "de", "squad": "en"})
    a.upsert([{"id": "germanquad--1", "title": "T", "text": "Haus"}, {"id": "squad--1", "title": "T", "text": "house"}])
    rows = {r["doc_id"]: r for r in fake.indexes["t"].values()}
    assert "content_de" in rows["germanquad--1"] and "content_en" in rows["squad--1"]
    assert a.ready() is True
    assert "secret-key" not in json.dumps(a.info())


def test_azure_refuses_a_key_in_the_config_file(tmp_path):
    p = tmp_path / "a.toml"
    p.write_text('endpoint = "https://x.search.windows.net"\napi_key = "k"\n')
    with pytest.raises(SystemExit):
        az.AzureSearchAdapter.from_config(str(p))


def test_azure_public_run_wipes_checks_and_ranks(built, tmp_path):
    fake = FakeAzure()
    out = r1.run(r1.Ring1Config(root=built, profile="public", out=tmp_path / "r", ready_poll_s=0.01),
                 _azure(fake, "bm25"), log=lambda m: None)
    run = json.loads((out / "run.json").read_text())
    assert run["publishable"] is True and run["system"]["name"] == "Azure AI Search"
    assert all(w["empty"]["ok"] for w in run["events"] if w["event"] == "wipe")
    m = json.loads((out / "metrics.json").read_text())
    assert all(e["errors"] == 0 for e in m["sets"].values())
    assert m["sets"]["squad"]["metrics"]["recall_at_50"]["mean"] > 0
    assert fake.searches and all(b["top"] == 50 for b in fake.searches)


def test_azure_takes_long_documents():
    fake = FakeAzure()
    a = _azure(fake, "bm25")
    a.set_languages({"cuad": "en"})
    a.upsert([{"id": "cuad--long", "text": "clause " * 20000}])        # 140,000 characters
    assert a.count() == 1
