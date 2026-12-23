# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Reports scores the way docs/01-method.md requires: pass rate and
critical-error rate with cluster-bootstrap intervals, per track, job and
slice; and paired comparisons with an exact McNemar test (docs/10-harness.md 10.8)."""

from __future__ import annotations

import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable

Score = dict[str, Any]


def load_scores(path: Path) -> list[Score]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _rate(rows: list[Score], key: Callable[[Score], bool]) -> float:
    return sum(1 for r in rows if key(r)) / len(rows) if rows else 0.0


def cluster_bootstrap(rows: list[Score], key: Callable[[Score], float], resamples: int = 2000,
                      seed: int = 2027) -> tuple[float, float]:
    """95% percentile interval of the mean of key over rows, resampling groups."""
    if not rows:
        return (0.0, 0.0)
    groups: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        groups[r.get("group") or r["card_id"]].append(key(r))
    sums = [(sum(v), len(v)) for v in groups.values()]
    rng = random.Random(seed)
    n = len(sums)
    stats = []
    for _ in range(resamples):
        s = c = 0.0
        for _ in range(n):
            a, b = sums[rng.randrange(n)]
            s += a
            c += b
        stats.append(s / c if c else 0.0)
    stats.sort()
    return stats[int(0.025 * resamples)], stats[min(resamples - 1, int(0.975 * resamples))]


def summarize(rows: list[Score], resamples: int = 2000, intervals: bool = True) -> dict[str, Any]:
    out = {"jobs": len(rows),
           "pass_rate": _rate(rows, lambda r: r["pass"]),
           "critical_error_rate": _rate(rows, lambda r: r["critical"]),
           "no_valid_response_rate": _rate(rows, lambda r: any(e["name"] == "no_valid_response" for e in r["errors"]))}
    if intervals and rows:
        out["pass_rate_ci95"] = cluster_bootstrap(rows, lambda r: float(r["pass"]), resamples)
        out["critical_error_rate_ci95"] = cluster_bootstrap(rows, lambda r: float(r["critical"]), resamples)
    lat = [r["latency_ms"] for r in rows if isinstance(r.get("latency_ms"), (int, float))]
    if lat:
        lat.sort()
        out["latency_ms_p50"] = round(statistics.median(lat), 1)
        out["latency_ms_p95"] = round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 1)
    return out


def _costs(rows: list[Score]) -> list[tuple[Score, dict[str, float]]]:
    """Calls and money (cost_usd, cost_chf, ...) of the jobs whose records carry them."""
    out = []
    for r in rows:
        u = {k: v for k, v in (r.get("usage") or {}).items() if (k == "calls" or k.startswith("cost_"))
             and isinstance(v, (int, float)) and not isinstance(v, bool)}
        if u:
            out.append((r, u))
    return out


def summarize_usage(rows: list[Score], per_job: bool = True) -> dict[str, Any]:
    """Cost and calls of a run and per job; empty when no record carries usage."""
    reported = _costs(rows)
    if not reported:
        return {}
    keys = sorted({k for _, u in reported for k in u})

    def column(k: str, us: list[dict[str, float]]) -> list[float]:
        return [u[k] for u in us if k in u]

    every = [u for _, u in reported]
    out: dict[str, Any] = {"jobs_reported": len(reported), "run": {k: round(sum(column(k, every)), 4) for k in keys}}
    if per_job:
        out["per_job"] = {k: {"mean": round(statistics.mean(column(k, every)), 4),
                              "median": round(statistics.median(column(k, every)), 4),
                              "max": max(column(k, every))} for k in keys}
        jobs = _by([r for r, _ in reported], lambda r: r["job"])
        out["by_job"] = {j: {k: round(statistics.mean(c), 4) for k in keys if (c := column(k, [u for _, u in _costs(rs)]))}
                         for j, rs in jobs.items()}
        out["jobs"] = {r["card_id"]: u for r, u in sorted(reported, key=lambda x: x[0]["card_id"])}
    return out


def _by(rows: list[Score], key: Callable[[Score], Any]) -> dict[str, list[Score]]:
    groups: dict[str, list[Score]] = defaultdict(list)
    for r in rows:
        k = key(r)
        if k is not None:
            groups[str(k)].append(r)
    return dict(sorted(groups.items()))


def build_report(rows: list[Score], run: dict[str, Any] | None = None, resamples: int = 2000,
                 sealed: bool = False) -> dict[str, Any]:
    rep: dict[str, Any] = {"run": {k: (run or {}).get(k) for k in ("run_id", "system", "mode", "started", "finished",
                                                                    "harness_version", "benchmark", "load_s")},
                           "overall": summarize(rows, resamples),
                           "by_track": {k: summarize(v, resamples) for k, v in _by(rows, lambda r: r["track"]).items()},
                           "by_split": {k: summarize(v, resamples, False) for k, v in _by(rows, lambda r: r["split"]).items()}}
    usage = summarize_usage(rows, per_job=not sealed)
    if usage:
        rep["usage"] = usage
    if sealed:
        rep["note"] = "Sealed jobs: track-level numbers only."
        return rep
    rep["by_job"] = {k: summarize(v, resamples, False) for k, v in _by(rows, lambda r: r["job"]).items()}
    rep["slices"] = {
        "lang": {k: summarize(v, 0, False) for k, v in _by(rows, lambda r: r.get("lang")).items()},
        "tier": {k: summarize(v, 0, False) for k, v in _by(rows, lambda r: r.get("tier")).items()},
        "licence_class": {k: summarize(v, 0, False) for k, v in _by(rows, lambda r: r.get("licence_class")).items()},
    }
    tags: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        for k, v in (r.get("difficulty") or {}).items():
            if isinstance(v, (str, bool)) and k != "lang":
                tags[k].add(str(v))
    rep["slices"]["difficulty"] = {
        k: {v: summarize([r for r in rows if str((r.get("difficulty") or {}).get(k)) == v], 0, False)
            for v in sorted(vals)} for k, vals in sorted(tags.items()) if len(vals) <= 12}
    errors: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        for e in r["errors"]:
            errors[r["job"]][e["name"]] += 1
    rep["errors_by_job"] = {j: dict(v) for j, v in sorted(errors.items())}
    return rep


# ---------------------------------------------------------------------- comparison

COMPARE_ON = ("pass", "answer_right", "sources_right")

def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from the discordant counts."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def compare(a: list[Score], b: list[Score], resamples: int = 2000, seed: int = 2027, on: str = "pass"
            ) -> dict[str, Any]:
    """Paired comparison of two runs on the jobs both attempted. `on` names what is compared: the pass, or for
    sourced_answer jobs one half of it (answer_right, sources_right)."""
    if on not in COMPARE_ON:
        raise ValueError(f"cannot compare on {on!r}, only on {list(COMPARE_ON)}")
    if on != "pass":
        if on == "sources_right":       # a question without an answer names no source to judge
            unjudged = {r["card_id"] for r in [*a, *b] if r["job_type"] == "sourced_answer"
                        and "answer_right" in r["diagnostics"] and on not in r["diagnostics"]}
            a, b = ([r for r in rows if r["card_id"] not in unjudged] for rows in (a, b))
        a, b = ([{**r, "pass": bool(r["diagnostics"].get(on))} for r in rows if r["job_type"] == "sourced_answer"]
                for rows in (a, b))
    ia, ib = {r["card_id"]: r for r in a}, {r["card_id"]: r for r in b}
    common = sorted(set(ia) & set(ib))
    out: dict[str, Any] = {"jobs": len(common)}
    if on != "pass":
        out["on"] = on
    tracks = sorted({ia[c]["track"] for c in common})
    for scope in ["overall"] + tracks:
        ids = [c for c in common if scope == "overall" or ia[c]["track"] == scope]
        if not ids:
            continue
        only_a = sum(1 for c in ids if ia[c]["pass"] and not ib[c]["pass"])
        only_b = sum(1 for c in ids if ib[c]["pass"] and not ia[c]["pass"])
        diff = (sum(ia[c]["pass"] for c in ids) - sum(ib[c]["pass"] for c in ids)) / len(ids)
        rows = [{"group": ia[c].get("group"), "card_id": c, "d": float(ia[c]["pass"]) - float(ib[c]["pass"])}
                for c in ids]
        lo, hi = cluster_bootstrap(rows, lambda r: r["d"], resamples, seed)
        rung = 4 if abs(diff) >= 0.10 and (lo > 0 or hi < 0) else 1
        out[scope] = {"jobs": len(ids), "pass_rate_a": sum(ia[c]["pass"] for c in ids) / len(ids),
                      "pass_rate_b": sum(ib[c]["pass"] for c in ids) / len(ids), "difference": diff,
                      "difference_ci95": (lo, hi), "only_a": only_a, "only_b": only_b,
                      "mcnemar_p": mcnemar_exact(only_a, only_b),
                      "supports_rung_at_most": rung}
    out["note"] = ("A rung 4 or 5 claim also needs the sealed split, pre-registration and every system at its best "
                   "documented setup (docs/01-method.md 1.1).")
    return out


# ---------------------------------------------------------------------- markdown

def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _ci(ci) -> str:
    return f"{_pct(ci[0])}–{_pct(ci[1])}" if ci else ""


def to_markdown(rep: dict[str, Any]) -> str:
    run = rep.get("run") or {}
    sysname = (run.get("system") or {}).get("name", "?")
    lines = [f"# Full Shift results: {sysname}", "",
             f"Run `{run.get('run_id')}`, mode {run.get('mode')}, harness {run.get('harness_version')}, "
             f"{run.get('started')} to {run.get('finished')}.", ""]
    o = rep["overall"]
    lines += ["| | Jobs | Passed | 95% interval | Critical errors | No valid response |",
              "| --- | ---: | ---: | --- | ---: | ---: |",
              f"| Overall | {o['jobs']} | {_pct(o['pass_rate'])} | {_ci(o.get('pass_rate_ci95'))} | "
              f"{_pct(o['critical_error_rate'])} | {_pct(o['no_valid_response_rate'])} |"]
    for k, v in rep["by_track"].items():
        lines.append(f"| {k} | {v['jobs']} | {_pct(v['pass_rate'])} | {_ci(v.get('pass_rate_ci95'))} | "
                     f"{_pct(v['critical_error_rate'])} | {_pct(v['no_valid_response_rate'])} |")
    if "by_job" in rep:
        lines += ["", "## By job", "", "| Job | Jobs | Passed | Critical errors | Latency p50 (ms) | Most frequent errors |",
                  "| --- | ---: | ---: | ---: | ---: | --- |"]
        for k, v in rep["by_job"].items():
            errs = sorted(rep["errors_by_job"].get(k, {}).items(), key=lambda x: -x[1])[:3]
            lines.append(f"| {k} | {v['jobs']} | {_pct(v['pass_rate'])} | {_pct(v['critical_error_rate'])} | "
                         f"{v.get('latency_ms_p50', '')} | {', '.join(f'{n} {c}' for n, c in errs)} |")
    if rep.get("usage"):
        lines += _usage_markdown(rep["usage"], o["jobs"])
    if rep.get("note"):
        lines += ["", rep["note"]]
    return "\n".join(lines) + "\n"


def _usage_markdown(usage: dict[str, Any], jobs: int) -> list[str]:
    lines = ["", "## Cost and calls", "", f"Reported by {usage['jobs_reported']} of {jobs} jobs.", ""]
    per_job = usage.get("per_job")
    lines += ["| | Run | Mean per job | Median | Largest |", "| --- | ---: | ---: | ---: | ---: |"] if per_job else \
        ["| | Run |", "| --- | ---: |"]
    for k, total in usage["run"].items():
        def money(x):
            return f"{x:.2g}" if 0 < x < 0.1 else f"{x:.2f}"
        name = "Calls" if k == "calls" else k.removeprefix("cost_").upper()
        cells = [f"{total:.0f}" if k == "calls" else money(total)]
        cells += [f"{per_job[k][x]:.1f}" if k == "calls" else money(per_job[k][x])
                  for x in ("mean", "median", "max")] if per_job else []
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return lines


def compare_markdown(cmp: dict[str, Any], name_a: str, name_b: str) -> str:
    lines = [f"# {name_a} vs {name_b}", "", f"{cmp['jobs']} jobs attempted by both" +
             (f", compared on {cmp['on']}." if "on" in cmp else "."), "",
             f"| Scope | Jobs | {name_a} | {name_b} | Difference | 95% interval | Only {name_a} | Only {name_b} | McNemar p | Rung ≤ |",
             "| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |"]
    for scope, v in cmp.items():
        if not isinstance(v, dict):
            continue
        lines.append(f"| {scope} | {v['jobs']} | {_pct(v['pass_rate_a'])} | {_pct(v['pass_rate_b'])} | "
                     f"{100 * v['difference']:+.1f} pts | {_ci(v['difference_ci95'])} | {v['only_a']} | "
                     f"{v['only_b']} | {v['mcnemar_p']:.3g} | {v['supports_rung_at_most']} |")
    lines += ["", cmp["note"]]
    return "\n".join(lines) + "\n"


def write_report(run_dir: Path, rows: list[Score], resamples: int = 2000, sealed: bool = False) -> dict[str, Any]:
    run = json.loads((run_dir / "run.json").read_text()) if (run_dir / "run.json").exists() else {}
    rep = build_report(rows, run, resamples, sealed)
    (run_dir / "report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False))
    (run_dir / "report.md").write_text(to_markdown(rep))
    return rep
