# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Run a system on ring 1 sets, in one of two profiles (docs/11-ring1.md).

internal  All internal sets are loaded together into one kept knowledge base
          and every query runs against all of them. Compared with the previous
          internal run. For measuring our own progress; never published.
public    One set at a time: wipe, check the system is empty, load only that
          set, run its official queries. A system that cannot prove it is empty
          gets a run marked unverified, which is not published.

Per query the runner records the ranking (document ids, best first), the
latency seen by the harness (the query's wall time) and, if the system reports
them, the server's own timings and its per-document scores. Results:
rankings.jsonl, metrics.json, run.json, report.md.

Internal queries are split once into a tuning half and a check half by a fixed
rule on the query id (`query_half`): values are chosen on the tuning half and
confirmed on the check half, so that many tried values do not fit the queries
they are judged on. Comparisons of internal runs show all queries and each half.
"""

from __future__ import annotations

import hashlib
import json
import platform
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from ..harness.adapter import Adapter
from . import metrics
from .data import RingSet, global_id, local_id, read_profile


@dataclass
class Ring1Config:
    root: Path                          # built sets (data/ring1)
    profile: str                        # internal | public
    out: Path = Path("results/ring1")
    sets: tuple[str, ...] = ()
    k: int = 50                         # documents asked for; Recall@50 needs 50
    concurrency: int = 4
    batch_size: int = 100
    ready_poll_s: float = 10.0
    ready_timeout_s: float = 6 * 3600.0
    skip_load: bool = False             # internal only: the system already holds these sets
    label: str = ""
    seed: int = 2027
    resamples: int = 2000
    previous: Path | None = None        # internal: compare with this run
    limit_queries: int | None = None    # smoke runs only; such a run is not comparable
    notes: dict[str, Any] = field(default_factory=dict)


class EmptyCheckFailed(SystemExit):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ring1Runner:
    def __init__(self, cfg: Ring1Config, adapter: Adapter, log: Callable[[str], None] | None = None):
        if cfg.profile not in ("internal", "public"):
            raise SystemExit(f"unknown profile {cfg.profile!r}")
        if cfg.profile == "public" and cfg.skip_load:
            raise SystemExit("the public profile always wipes and loads; --skip-load is for internal runs")
        if not 1 <= cfg.k <= 50:
            raise SystemExit("k must be 1..50")
        self.cfg, self.adapter = cfg, adapter
        self.log = log or (lambda m: print(m, flush=True))
        self.info = adapter.info() or {}
        self.use_rank = "rank" in (self.info.get("job_types") or [])
        self.events: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ run

    def run(self) -> Path:
        cfg = self.cfg
        sets = read_profile(cfg.root, cfg.profile, cfg.sets)
        if hasattr(self.adapter, "set_languages"):
            self.adapter.set_languages({s.name: s.language for s in sets})
        run_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{cfg.profile}-{uuid.uuid4().hex[:6]}"
        out = cfg.out / run_id
        out.mkdir(parents=True, exist_ok=True)
        started = _now()
        self.log(f"ring 1 {cfg.profile}: {', '.join(s.name for s in sets)} on {self.info.get('name', self.adapter.name)}"
                 f" (job type {'rank' if self.use_rank else 'lookup'})")

        records: list[dict[str, Any]] = []
        verified = True
        if cfg.profile == "internal":
            if not cfg.skip_load:
                # As in the job harness: reset, then load. A system that syncs (only
                # changed documents are sent again) keeps its knowledge base.
                self.adapter.reset()
                self._load([d for s in sets for d in s.documents()])
            for s in sets:
                records += self._run_set(s)
        else:
            for s in sets:
                ok = self._wipe_and_check(s.name)
                verified &= ok
                self._load(s.documents())
                records += self._run_set(s)

        with (out / "rankings.jsonl").open("w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        result = score(records, {s.name: s for s in sets}, cfg.resamples, cfg.seed)
        (out / "metrics.json").write_text(json.dumps(result, indent=2))
        for name, t in result.get("server_ms", {}).items():
            self.log(f"server timing {name}: p50 {t['p50']:.1f} ms, p95 {t['p95']:.1f} ms over {t['queries']} queries")
        run = {"run_id": run_id, "ring": 1, "profile": cfg.profile, "label": cfg.label,
               "benchmark_version": __version__, "started": started, "finished": _now(),
               "system": self.info, "job_type": "rank" if self.use_rank else "lookup",
               "verified_empty": verified if cfg.profile == "public" else None,
               "publishable": cfg.profile == "public" and verified and cfg.limit_queries is None,
               "sets": {s.name: {k: s.meta.get(k) for k in ("fingerprint", "documents", "queries", "judged_queries",
                                                            "characters", "source", "licence", "queries_from",
                                                            "overlap", "warnings") if s.meta.get(k) is not None}
                        for s in sets},
               "config": {**{k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(cfg).items()}},
               "machine": {"python": platform.python_version(), "platform": platform.platform()},
               "events": self.events}
        (out / "run.json").write_text(json.dumps(run, indent=2, ensure_ascii=False, default=str))
        comparison = None
        if cfg.previous:
            comparison = compare_runs(cfg.previous, out, cfg.resamples, cfg.seed)
            (out / "compare.json").write_text(json.dumps(comparison, indent=2))
        (out / "report.md").write_text(report_markdown(run, result, comparison))
        self.adapter.close()
        lat = result.get("latency_ms") or {}
        self.log(f"ring 1 {cfg.profile} done -> {out}"
                 + (f" (query time p50 {lat['p50']:.0f} ms, p95 {lat['p95']:.0f} ms)" if lat else ""))
        return out

    # ------------------------------------------------------------------ steps

    def _wipe_and_check(self, set_name: str) -> bool:
        wipe = getattr(self.adapter, "wipe", None)
        check = getattr(self.adapter, "verify_empty", None)
        t0 = time.time()
        if wipe is None:
            self.adapter.reset()
            res: dict[str, Any] = {"ok": None, "note": "adapter has no wipe(); reset() used"}
        else:
            res = wipe() or {}
            if res.get("ok") is False:
                raise EmptyCheckFailed(f"wipe before {set_name} failed: {res}")
        empty = check() if check else {"ok": None, "note": "adapter has no verify_empty()"}
        self.events.append({"event": "wipe", "set": set_name, "at": _now(), "seconds": round(time.time() - t0, 1),
                            "wipe": res, "empty": empty})
        if empty.get("ok") is False:
            raise EmptyCheckFailed(f"system not empty before loading {set_name}: {empty}")
        ok = empty.get("ok") is True
        self.log(f"{set_name}: wiped, empty check {'passed' if ok else 'not available: run is unverified'}")
        return ok

    def _load(self, docs: list[dict[str, Any]]) -> None:
        t0 = time.time()
        for i in range(0, len(docs), self.cfg.batch_size):
            self.adapter.upsert(docs[i:i + self.cfg.batch_size])
            n = min(i + self.cfg.batch_size, len(docs))
            if n == len(docs) or (n // self.cfg.batch_size) % 10 == 0:
                self.log(f"load: {n}/{len(docs)} documents handed over ({time.time() - t0:.0f}s)")
        waited, ready = self._wait_ready()
        self.events.append({"event": "load", "documents": len(docs), "at": _now(),
                            "seconds": round(time.time() - t0, 1), "ready": ready})
        self.log(f"load: ready={ready} after {waited:.0f}s")

    def _wait_ready(self) -> tuple[float, bool]:
        t0 = time.monotonic()
        stated = float(self.info.get("stated_indexing_delay_s") or 0)
        while True:
            r = self.adapter.ready()
            elapsed = time.monotonic() - t0
            if r is True:
                return elapsed, True
            if r is None:
                time.sleep(max(0.0, stated - elapsed))
                return time.monotonic() - t0, False
            if elapsed >= self.cfg.ready_timeout_s:
                return elapsed, False
            time.sleep(self.cfg.ready_poll_s)

    def _run_set(self, s: RingSet) -> list[dict[str, Any]]:
        qids = list(s.queries)
        if self.cfg.limit_queries:
            qids = qids[: self.cfg.limit_queries]
        t0 = time.time()

        def one(qid: str) -> dict[str, Any]:
            return self._query(s, qid)

        with ThreadPoolExecutor(max_workers=max(1, self.cfg.concurrency)) as ex:
            out = list(ex.map(one, qids))
        errors = sum(1 for r in out if r.get("error"))
        self.log(f"{s.name}: {len(out)} queries in {time.time() - t0:.0f}s, {errors} errors")
        return out

    def _query(self, s: RingSet, qid: str) -> dict[str, Any]:
        rid = f"r1-{s.name}-{qid}"
        inp = {"query": s.queries[qid], "k": self.cfg.k, "set": s.name, "language": s.language}
        req = {"run_job_id": rid, "job_type": "rank" if self.use_rank else "lookup", "input": inp}
        t0 = time.perf_counter()
        rec: dict[str, Any] = {"set": s.name, "query_id": qid}
        try:
            res = self.adapter.run(req) or {}
        except Exception as e:  # recorded, scored as an empty ranking
            rec.update(ranking=[], latency_ms=round((time.perf_counter() - t0) * 1000, 1),
                       error=f"{type(e).__name__}: {str(e)[:300]}")
            return rec
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        resp = res.get("response") or {}
        if self.use_rank:
            gids = [str(d) for d in resp.get("documents", [])]
        else:
            gids = [str(p.get("doc_id")) for p in resp.get("passages", [])]
        own = []
        foreign = 0
        for g in metrics.dedupe(gids):
            lid = local_id(s.name, g)
            if lid is None:
                foreign += 1           # internal profile: a document of another set
                continue
            own.append(lid)
        rec["ranking"] = own[: self.cfg.k]
        if foreign:
            rec["other_sets"] = foreign
        trace = res.get("trace") or {}
        if isinstance(trace, dict) and trace.get("server_ms"):
            rec["server_ms"] = trace["server_ms"]
        if isinstance(trace, dict) and isinstance(trace.get("scores"), list):
            # The system's own numbers per returned document ({"doc": id, ...}), kept
            # for later reading; ids mapped like the ranking, other sets' documents dropped.
            scores = []
            for item in trace["scores"]:
                if isinstance(item, dict) and "doc" in item:
                    lid = local_id(s.name, str(item["doc"]))
                    if lid is not None:
                        scores.append({**item, "doc": lid})
            rec["scores"] = scores[: self.cfg.k]
        return rec


# ---------------------------------------------------------------------- scoring

def score(records: list[dict[str, Any]], sets: dict[str, RingSet], resamples: int = 2000,
          seed: int = 2027) -> dict[str, Any]:
    by_set: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_set.setdefault(r["set"], []).append(r)
    out: dict[str, Any] = {"sets": {}}
    macro: dict[str, list[float]] = {m: [] for m in metrics.METRICS}
    for name, recs in by_set.items():
        s = sets[name]
        judged = set(s.judged_queries())
        rows = []
        unjudged_hits = []
        for r in recs:
            if r["query_id"] in judged:
                rows.append(metrics.per_query(r["ranking"], s.qrels[r["query_id"]]))
            else:
                unjudged_hits.append(len(r["ranking"]))
        lat = sorted(r["latency_ms"] for r in recs if "latency_ms" in r)
        entry = {"queries": len(rows), "errors": sum(1 for r in recs if r.get("error")),
                 "metrics": metrics.summarize(rows, resamples, seed) if rows else {},
                 "latency_ms": _percentiles(lat)}
        groups = s.meta.get("query_groups") or {}
        if groups:
            per: dict[str, list[dict[str, float]]] = {}
            for r in recs:
                if r["query_id"] in judged:
                    per.setdefault(groups.get(r["query_id"], "other"), []).append(
                        metrics.per_query(r["ranking"], s.qrels[r["query_id"]]))
            entry["groups"] = {g: {"queries": len(v), **{m: metrics.mean([x[m] for x in v]) for m in metrics.METRICS}}
                               for g, v in sorted(per.items())}
        if unjudged_hits:
            entry["no_answer_queries"] = {"queries": len(unjudged_hits),
                                          "returned_nothing": sum(1 for n in unjudged_hits if n == 0)}
        if not s.in_mean:
            entry["in_mean"] = False
        out["sets"][name] = entry
        for m in metrics.METRICS:
            if rows and s.in_mean:
                macro[m].append(entry["metrics"][m]["mean"])
    out["macro_mean"] = {m: metrics.mean(v) for m, v in macro.items() if v}
    timings = _server_timings(records)
    if timings:
        out["server_ms"] = timings
    out["latency_ms"] = _percentiles(sorted(r["latency_ms"] for r in records if "latency_ms" in r))
    return out


def _at(xs: list[float], q: float) -> float:
    """The value at quantile q of a sorted, non-empty list."""
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def _percentiles(xs: list[float]) -> dict[str, float]:
    """Nearest-rank percentiles of sorted values."""
    if not xs:
        return {}
    return {"p50": _at(xs, 0.5), "p90": _at(xs, 0.9), "p95": _at(xs, 0.95), "p99": _at(xs, 0.99), "max": xs[-1]}


def _server_timings(records: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Each timing the system reported about itself, over all queries of the run that carry it."""
    values: dict[str, list[float]] = {}
    for r in records:
        for name, ms in (r.get("server_ms") or {}).items():
            if isinstance(ms, (int, float)) and not isinstance(ms, bool):
                values.setdefault(name, []).append(float(ms))
    return {name: {"queries": len(xs), "p50": _at(xs, 0.5), "p95": _at(xs, 0.95), "max": xs[-1]}
            for name, xs in ((n, sorted(v)) for n, v in sorted(values.items()))}


HALVES = ("tuning", "check")


def query_half(query_id: str) -> str:
    """The fixed split of internal queries: the first byte of sha256(query id) even
    is the tuning half, odd the check half. Never changes between runs or versions."""
    return "tuning" if hashlib.sha256(str(query_id).encode("utf-8")).digest()[0] % 2 == 0 else "check"


def latencies(run_dir: Path) -> dict[str, list[float]]:
    """set -> the harness's query times (ms) of a stored run; "all" holds every set."""
    out: dict[str, list[float]] = {"all": []}
    for line in (run_dir / "rankings.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if "latency_ms" in r:
            out.setdefault(r["set"], []).append(float(r["latency_ms"]))
            out["all"].append(float(r["latency_ms"]))
    return out


def per_query_values(run_dir: Path) -> dict[str, dict[str, dict[str, float]]]:
    """set -> metric -> query id -> value, recomputed from rankings.jsonl and the
    sets as recorded in run.json (fingerprints must match to compare)."""
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    root = Path(run["config"]["root"])
    sets = {s.name: s for s in read_profile(root, run["profile"], list(run["sets"]))}
    out: dict[str, dict[str, dict[str, float]]] = {}
    for line in (run_dir / "rankings.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        s = sets[r["set"]]
        if r["query_id"] not in s.qrels or not any(g > 0 for g in s.qrels[r["query_id"]].values()):
            continue
        for m, v in metrics.per_query(r["ranking"], s.qrels[r["query_id"]]).items():
            out.setdefault(r["set"], {}).setdefault(m, {})[r["query_id"]] = v
    return out


def _outside_the_mean(run_dir: Path) -> set[str]:
    """The sets a stored run reports outside the mean of sets (`in_mean: false`)."""
    path = run_dir / "metrics.json"
    sets = json.loads(path.read_text(encoding="utf-8"))["sets"] if path.exists() else {}
    return {name for name, e in sets.items() if e.get("in_mean") is False}


def compare_runs(a: Path, b: Path, resamples: int = 2000, seed: int = 2027) -> dict[str, Any]:
    """b against a, paired by query, per set and metric. Sets whose data changed
    between the runs (other fingerprint) are not compared.

    `all` pools the queries of every compared set (set and query id as the pair), without
    the sets that stay out of the mean of sets (`in_mean: false`).
    When both runs are internal, `halves` repeats the per-set and pooled numbers for
    the tuning and the check half (`query_half`). `latency_ms` gives p50 and p95 of
    the query time of each run."""
    ra = json.loads((a / "run.json").read_text(encoding="utf-8"))
    rb = json.loads((b / "run.json").read_text(encoding="utf-8"))
    va, vb = per_query_values(a), per_query_values(b)
    out: dict[str, Any] = {"a": ra["run_id"], "b": rb["run_id"], "sets": {}, "skipped": {}}
    compared = []
    outside = _outside_the_mean(a) | _outside_the_mean(b)
    for name in sorted(set(va) & set(vb)):
        fa = ra["sets"].get(name, {}).get("fingerprint")
        fb = rb["sets"].get(name, {}).get("fingerprint")
        if fa != fb:
            out["skipped"][name] = "set data changed between the runs"
            continue
        compared.append(name)
    if outside & set(compared):
        out["not_in_all"] = sorted(outside & set(compared))

    def diffs(keep: Callable[[str], bool]) -> dict[str, Any]:
        per_set: dict[str, Any] = {}
        pooled_a: dict[str, dict[str, float]] = {m: {} for m in metrics.METRICS}
        pooled_b: dict[str, dict[str, float]] = {m: {} for m in metrics.METRICS}
        for name in compared:
            per_set[name] = {}
            for m in metrics.METRICS:
                if m not in va[name] or m not in vb[name]:
                    continue
                xa = {q: v for q, v in va[name][m].items() if keep(q)}
                xb = {q: v for q, v in vb[name][m].items() if keep(q)}
                per_set[name][m] = metrics.paired_difference(xa, xb, resamples, seed)
                if name in outside:
                    continue
                pooled_a[m].update({f"{name}/{q}": v for q, v in xa.items()})
                pooled_b[m].update({f"{name}/{q}": v for q, v in xb.items()})
        pooled = {m: metrics.paired_difference(pooled_a[m], pooled_b[m], resamples, seed)
                  for m in metrics.METRICS if pooled_a[m] and pooled_b[m]}
        return {"sets": per_set, "all": pooled}

    everything = diffs(lambda q: True)
    out["sets"], out["all"] = everything["sets"], everything["all"]
    if ra.get("profile") == "internal" and rb.get("profile") == "internal":
        out["halves"] = {h: diffs(lambda q, h=h: query_half(q) == h) for h in HALVES}
    la, lb = latencies(a), latencies(b)
    out["latency_ms"] = {"a": _percentiles(sorted(la["all"])), "b": _percentiles(sorted(lb["all"])),
                         "sets": {n: {"a": _percentiles(sorted(la.get(n, []))), "b": _percentiles(sorted(lb.get(n, [])))}
                                  for n in compared}}
    return out


def repeat_check(a: Path, b: Path, tolerance: float = 1e-9) -> dict[str, Any]:
    """Two runs of the same system on the same data should rank alike. A drift
    shows state that queries leave behind (stored query vectors, feedback,
    caches): the benchmark tenant must not learn from the benchmark."""
    def rankings(d: Path) -> dict[tuple[str, str], list[str]]:
        out = {}
        for line in (d / "rankings.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            out[(r["set"], r["query_id"])] = r["ranking"]
        return out
    ra, rb = rankings(a), rankings(b)
    common = sorted(set(ra) & set(rb))
    changed = [k for k in common if ra[k][:10] != rb[k][:10]]
    va, vb = per_query_values(a), per_query_values(b)
    drift = {}
    for name in va:
        for m in metrics.METRICS:
            x, y = va[name].get(m, {}), vb.get(name, {}).get(m, {})
            qs = set(x) & set(y)
            if qs:
                d = metrics.mean([y[q] - x[q] for q in qs])
                if abs(d) > tolerance:
                    drift.setdefault(name, {})[m] = d
    return {"queries": len(common), "top10_changed": len(changed),
            "examples": [f"{s}/{q}" for s, q in changed[:10]], "metric_drift": drift,
            "stable": not changed and not drift}


# ---------------------------------------------------------------------- report

_NAMES = {"ndcg_at_10": "nDCG@10", "recall_at_50": "Recall@50", "mrr_at_10": "MRR@10"}


def _diff_rows(label: str, ms: dict[str, Any]) -> list[str]:
    out = []
    for m in metrics.METRICS:
        d = ms.get(m)
        if d:
            out.append(f"| {label} | {_NAMES[m]} | {d['queries']} | {d['mean']:+.3f} | [{d['low']:+.3f}, {d['high']:+.3f}] | "
                       f"{d['better']} | {d['worse']} |")
    return out


def compare_markdown(comparison: dict[str, Any]) -> str:
    """The paired comparison of two runs: per set and over all sets, then (internal
    runs) the same for the tuning and the check half, then the query times."""
    head = ["| Set | Metric | Queries | Difference | 95 % interval | Better | Worse |",
            "| --- | --- | ---: | ---: | --- | ---: | ---: |"]
    lines = [f"## Change against `{comparison['a']}`", "", f"`{comparison['b']}` minus `{comparison['a']}`, "
             "paired by query.", ""]

    def block(part: dict[str, Any]) -> list[str]:
        rows = []
        for name, ms in part.get("sets", {}).items():
            rows += _diff_rows(name, ms)
        if len(set(part.get("sets", {})) - set(comparison.get("not_in_all", []))) > 1:
            rows += _diff_rows("**all sets**", part.get("all") or {})
        return head + rows

    lines += ["### All queries", ""] + block(comparison)
    halves = comparison.get("halves") or {}
    for h in HALVES:
        if h in halves:
            lines += ["", f"### {h.capitalize()} half (sha256 of the query id: first byte "
                          f"{'even' if h == 'tuning' else 'odd'})", ""] + block(halves[h])
    lines += ([""] if comparison.get("not_in_all") else []) + [
        f"- {name}: not part of **all sets**." for name in comparison.get("not_in_all", [])]
    for name, why in comparison.get("skipped", {}).items():
        lines.append(f"- {name} not compared: {why}.")
    lat = comparison.get("latency_ms")
    if lat:
        def cell(x: dict[str, float]) -> str:
            return f"{x['p50']:.0f} / {x['p95']:.0f}" if x else "n/a"
        lines += ["", "### Query time (harness wall time, ms, p50 / p95)", "",
                  f"| Set | `{comparison['a']}` | `{comparison['b']}` |", "| --- | ---: | ---: |"]
        for name, v in lat.get("sets", {}).items():
            lines.append(f"| {name} | {cell(v['a'])} | {cell(v['b'])} |")
        lines.append(f"| **all** | {cell(lat['a'])} | {cell(lat['b'])} |")
    return "\n".join(lines) + "\n"


def report_markdown(run: dict[str, Any], result: dict[str, Any], comparison: dict[str, Any] | None = None,
                    references: dict[str, Any] | None = None) -> str:
    sysname = run["system"].get("name", "system")
    lines = [f"# Full Shift ring 1, {run['profile']} profile: {sysname}", "",
             f"Run `{run['run_id']}`, benchmark {run['benchmark_version']}, job type `{run['job_type']}`, "
             f"{run['started']} to {run['finished']}.", ""]
    if run.get("label"):
        lines += [f"Label: {run['label']}.", ""]
    if run["profile"] == "internal":
        lines += ["Internal run: dev and train queries over one kept knowledge base. "
                  "For measuring progress only. **Not for publication.**", ""]
    elif run.get("publishable"):
        lines += ["Public run: each set loaded alone into a system checked to be empty, official test queries.", ""]
    else:
        lines += ["Public profile, but **not publishable**: the empty check was not available or the "
                  "run was limited to some queries.", ""]
    lines += ["| Set | Queries | nDCG@10 | Recall@50 | MRR@10 | p50 ms | p95 ms | Errors |",
              "| --- | ---: | --- | --- | --- | ---: | ---: | ---: |"]
    for name, e in result["sets"].items():
        cells = []
        for m in metrics.METRICS:
            v = e["metrics"].get(m)
            cells.append(f"{v['mean']:.3f} [{v['low']:.3f}, {v['high']:.3f}]" if v else "n/a")
        lat = e.get("latency_ms", {})
        lines.append(f"| {name} | {e['queries']} | {' | '.join(cells)} | {lat.get('p50', 0):.0f} | "
                     f"{lat.get('p95', lat.get('p90', 0)):.0f} | {e['errors']} |")
    if result.get("macro_mean"):
        mm = result["macro_mean"]
        lines.append(f"| **mean of sets** | | {mm.get('ndcg_at_10', 0):.3f} | {mm.get('recall_at_50', 0):.3f} | "
                     f"{mm.get('mrr_at_10', 0):.3f} | | | |")
    lat = result.get("latency_ms") or {}
    if lat:
        lines += ["", f"Query time over all queries (harness wall time): p50 {lat['p50']:.0f} ms, "
                      f"p95 {lat['p95']:.0f} ms."]
    lines += ["", "Brackets: 95 % percentile bootstrap interval over queries."]
    for name, e in result["sets"].items():
        if "no_answer_queries" in e:
            n = e["no_answer_queries"]
            lines.append(f"- {name}: {n['queries']} queries have no relevant document; "
                         f"{n['returned_nothing']} of them returned nothing (not part of the metrics).")
    lines += [f"- {name}: not part of the mean of sets." for name, e in result["sets"].items()
              if e.get("in_mean") is False]
    if result.get("server_ms"):
        lines += ["", "### Server timings", "", "As the system reports them, over all queries of the run that carry one.",
                  "", "| Timing | Queries | p50 ms | p95 ms | max ms |", "| --- | ---: | ---: | ---: | ---: |"]
        lines += [f"| {name} | {t['queries']} | {t['p50']:.1f} | {t['p95']:.1f} | {t['max']:.1f} |"
                  for name, t in result["server_ms"].items()]
    for name, e in result["sets"].items():
        if e.get("groups"):
            lines += ["", f"### {name} by query group", "", "| Group | Queries | nDCG@10 | Recall@50 | MRR@10 |",
                      "| --- | ---: | ---: | ---: | ---: |"]
            for g, v in e["groups"].items():
                lines.append(f"| {g} | {v['queries']} | {v['ndcg_at_10']:.3f} | {v['recall_at_50']:.3f} | {v['mrr_at_10']:.3f} |")
    notes = [(n, s) for n, s in run["sets"].items() if s.get("overlap") or s.get("warnings")]
    if notes:
        lines += ["", "## Notes on the data", ""]
        for n, s in notes:
            if s.get("overlap"):
                lines.append(f"- {n}: {s['overlap']}.")
            for w in s.get("warnings", []):
                lines.append(f"- {n}: {w}.")
    if comparison:
        lines += [""] + compare_markdown(comparison).rstrip("\n").split("\n")
    if references:
        rows = [(n, r) for n, rs in references.items() if n in result["sets"] for r in rs]
        if rows:
            lines += ["", "## Published numbers on the same sets", "",
                      "| Set | System | Metric | Value | Source |", "| --- | --- | --- | ---: | --- |"]
            for n, r in rows:
                lines.append(f"| {n} | {r['system']} | {_NAMES.get(r['metric'], r['metric'])} | {r['value']:.3f} | "
                             f"{r['source']} |")
            lines.append("")
            lines.append("Published numbers come from other papers or leaderboards with their own setup; "
                         "they are context, not a paired comparison.")
    ev = [e for e in run.get("events", []) if e["event"] == "wipe"]
    if ev:
        lines += ["", "## Empty checks", ""]
        for e in ev:
            lines.append(f"- {e['set']}: wipe {e['wipe'].get('ok')}, empty {e['empty'].get('ok')} "
                         f"({', '.join(f'{k} {v}' for k, v in e['empty'].items() if k != 'ok')})")
    return "\n".join(lines) + "\n"


def load_references(path: Path | None) -> dict[str, Any] | None:
    """A JSON file: set -> [{system, metric, value, source}]. Only numbers someone
    has checked in a paper or leaderboard belong there; the file ships empty."""
    if not path or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def run(cfg: Ring1Config, adapter: Adapter, log: Callable[[str], None] | None = None) -> Path:
    return Ring1Runner(cfg, adapter, log).run()
