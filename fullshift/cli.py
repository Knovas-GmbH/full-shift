# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Command line: fetch data, build packs, validate jobs, print catalogue and statistics.

  fullshift fetch legal                 download the verified datasets into data/raw
  fullshift build legal                 build corpus and job cards into data/built/legal
  fullshift validate data/built/legal   check every job against the corpus
  fullshift stats data/built/legal      counts per job, track, split, tier, licence
  fullshift catalogue legal             the pack's jobs as a table
  fullshift inspect FILE                keys of the first records of a JSON Lines file
  fullshift schema                      JSON Schema of a job card
  fullshift sample-size --diff 0.1 --discordance 0.2

  fullshift run --built data/built/legal --adapter bm25        run a system, write responses
  fullshift score results/<run-id> --built data/built/legal    score them by docs/06-pass-rules.md
  fullshift report results/<run-id>                            report.json and report.md
  fullshift compare results/<run-a> results/<run-b>            paired comparison
  fullshift serve --adapter bm25 --port 8080                   serve an adapter over HTTP

  fullshift ring1 fetch                                   download ring 1 sources into data/raw/ring1
  fullshift ring1 build                                   build internal and public sets into data/ring1
  fullshift ring1 run --profile internal --adapter ring1-bm25 [--previous results/ring1/<run>]
  fullshift ring1 run --profile public --adapter ring1-bm25   wipe, check empty, load, run, per set
  fullshift ring1 report results/ring1/<run> [--references refs.json]
  fullshift ring1 compare results/ring1/<a> results/ring1/<b>
  fullshift ring1 repeat-check results/ring1/<a> results/ring1/<b>

  fullshift brainset questions --built data/built/legal --out results/brainset     questions.jsonl (open splits)
  fullshift brainset azure-load --built data/built/legal --azure-config azure.toml
  fullshift brainset azure-run --azure-config azure.toml --model anthropic:<model> --out results/brainset
  fullshift brainset score --out results/brainset --answers answers.jsonl --name "System X"
  fullshift brainset compare --out results/brainset       compare.md of every scored system
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def _cmd_fetch(a: argparse.Namespace) -> None:
    from . import fetch
    if a.pack != "legal":
        raise SystemExit(f"unknown pack {a.pack!r}")
    raw = Path(a.raw)
    sources = set(a.sources.split(","))
    if "cuad" in sources:
        fetch.fetch_cuad(raw / "cuad", keep_pdfs=a.keep_pdfs)
    if "openlegaldata" in sources:
        fetch.fetch_openlegaldata(raw / "openlegaldata", config=a.old_config)
    if "bsard" in sources:
        fetch.fetch_bsard(raw / "bsard")


def _cmd_build(a: argparse.Namespace) -> None:
    from .build import default_sealed_dir
    if a.pack != "legal":
        raise SystemExit(f"unknown pack {a.pack!r}")
    from .packs import legal
    field_map = dict(kv.split("=", 1) for kv in a.field_map)
    manifest = legal.build(
        Path(a.raw), Path(a.out or f"data/built/{a.pack}"),
        Path(a.sealed_out) if a.sealed_out else default_sealed_dir(a.pack),
        seed=a.seed, include_non_commercial=a.include_non_commercial, field_map=field_map,
        max_cases=a.max_cases, per_category_cap=a.per_category_cap, per_job_cap=a.per_job_cap)
    _print_stats(manifest)


def _cmd_validate(a: argparse.Namespace) -> None:
    from .validate import validate_dir
    n, problems = validate_dir(Path(a.built), Path(a.sealed) if a.sealed else None)
    for p in problems[:200]:
        print(p)
    print(f"{n} jobs checked, {len(problems)} problems")
    if problems:
        sys.exit(1)


def _print_stats(m: dict) -> None:
    d, j = m["documents"], m["jobs"]
    print(f"\nPack {m['pack']} (builder {m['builder_version']}), seal key: {m['seal_key']}")
    print(f"Documents: {d['total']}  by source {d['by_source']}  by language {d['by_language']}")
    print(f"Jobs: {j['total']}  by split {j['by_split']}")
    print(f"  by track {j['by_track']}")
    print(f"  by job   {j['by_job']}")
    print(f"  by tier  {j['by_tier']}  by licence {j['by_licence_class']}")
    for n in m.get("notes", []):
        print(f"  note: {n}")


def _cmd_stats(a: argparse.Namespace) -> None:
    m = json.loads((Path(a.built) / "manifest.json").read_text(encoding="utf-8"))
    _print_stats(m)


def _cmd_catalogue(a: argparse.Namespace) -> None:
    from .build import load_catalogue
    cat = load_catalogue(a.pack)
    print("| Job | Track | Type | Real job | Pass rule | Status |")
    print("| --- | --- | --- | --- | --- | --- |")
    for j in cat.values():
        print(f"| {j['id']} {j['title']} | {j['track']} | {j['job_type']} | {j['real_job']} | "
              f"{j['pass_rule']} | {j['status']} |")


def _cmd_inspect(a: argparse.Namespace) -> None:
    path = Path(a.file)
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= a.n:
                break
            rec = json.loads(line)
            short = {k: (v[:80] + "..." if isinstance(v, str) and len(v) > 80 else v)
                     for k, v in rec.items()}
            print(json.dumps(short, ensure_ascii=False, default=str)[:2000])


def _cmd_schema(a: argparse.Namespace) -> None:
    from .jobcard import json_schema
    print(json.dumps(json_schema(), indent=2))


def _cmd_sample_size(a: argparse.Namespace) -> None:
    from .stats import jobs_for_paired_difference
    n = jobs_for_paired_difference(a.diff, a.discordance, a.alpha, a.power)
    print(f"{n} jobs to detect a {a.diff:.0%} difference at {a.discordance:.0%} disagreement "
          f"(alpha {a.alpha}, power {a.power})")


def _cmd_run(a: argparse.Namespace) -> None:
    from .harness.adapter import load_adapter
    from .harness.runner import RunConfig, run
    adapter = load_adapter(a.adapter, a.adapter_config)
    system = None
    if a.mode == "component":
        from .harness import llm
        from .harness.answerer import ComponentSystem
        if not a.answerer:
            raise SystemExit("component mode needs --answerer (anthropic:<model> or openai:<model>@<url>)")
        system = ComponentSystem(adapter, llm.from_spec(a.answerer))
    cfg = RunConfig(built=Path(a.built), out=Path(a.out), splits=tuple(a.split.split(",")),
                    sealed=Path(a.sealed) if a.sealed else None, mode=a.mode, seed=a.seed,
                    concurrency=a.concurrency, timeout_s=a.timeout, freshness_delay_s=a.freshness_delay,
                    ready_poll_s=a.ready_poll, jobs=tuple(x for x in a.jobs.split(",") if x),
                    per_job=a.per_job, skip_load=a.skip_load, label=a.label,
                    notes={"answerer": a.answerer} if a.answerer else {})
    out = run(cfg, adapter, system)
    print(out)


def _cmd_score(a: argparse.Namespace) -> None:
    from .corpus import load_corpus
    from .harness.runner import RunConfig, load_cards
    from .harness.score import load_records, score_records, write_scores
    run_dir = Path(a.run_dir)
    run = json.loads((run_dir / "run.json").read_text())
    conf = run["config"]
    built = Path(a.built or conf["built"])
    cfg = RunConfig(built=built, splits=tuple(s for s in conf["splits"] if s != "sealed"),
                    jobs=tuple(conf.get("jobs") or ()), per_job=conf.get("per_job"), seed=conf["seed"])
    corpus = load_corpus(built / "corpus.jsonl")
    cards = load_cards(cfg) if cfg.splits else []
    scores = score_records(cards, load_records(run_dir / "responses.jsonl"), corpus)
    write_scores(run_dir / "scores.jsonl", scores)
    passed = sum(s["pass"] for s in scores)
    print(f"{len(scores)} jobs scored, {passed} passed")
    if a.sealed:
        sealed = Path(a.sealed)
        scfg = RunConfig(built=built, splits=("sealed",), sealed=sealed, jobs=cfg.jobs, per_job=cfg.per_job,
                         seed=cfg.seed)
        sdir = sealed / "results" / run["run_id"]
        s_scores = score_records(load_cards(scfg), load_records(sdir / "responses.jsonl"), corpus)
        write_scores(sdir / "scores.jsonl", s_scores)
        print(f"{len(s_scores)} sealed jobs scored (written to the sealed directory)")


def _cmd_report(a: argparse.Namespace) -> None:
    from .harness.report import load_scores, write_report
    run_dir = Path(a.run_dir)
    rows = load_scores(run_dir / "scores.jsonl")
    rep = write_report(run_dir, rows, a.resamples)
    o = rep["overall"]
    print(f"{o['jobs']} jobs, {100 * o['pass_rate']:.1f}% passed, "
          f"{100 * o['critical_error_rate']:.1f}% with a critical error -> {run_dir / 'report.md'}")
    if a.sealed:
        from .harness.report import build_report
        sdir = Path(a.sealed) / "results" / run_dir.name
        srep = build_report(load_scores(sdir / "scores.jsonl"), None, a.resamples, sealed=True)
        (run_dir / "report-sealed.json").write_text(json.dumps(srep, indent=2))
        print("sealed: track-level numbers in report-sealed.json")


def _cmd_compare(a: argparse.Namespace) -> None:
    from .harness.report import compare, compare_markdown, load_scores
    ra, rb = Path(a.run_a), Path(a.run_b)
    cmp = compare(load_scores(ra / "scores.jsonl"), load_scores(rb / "scores.jsonl"), a.resamples, on=a.on)
    md = compare_markdown(cmp, a.name_a or ra.name, a.name_b or rb.name)
    if a.out:
        Path(a.out).write_text(md)
    print(md)


def _cmd_serve(a: argparse.Namespace) -> None:
    from .harness.adapter import load_adapter, serve
    server = serve(load_adapter(a.adapter, a.adapter_config), a.host, a.port)
    print(f"serving {a.adapter} on http://{a.host}:{a.port}")
    server.serve_forever()


def _cmd_ring1(a: argparse.Namespace) -> None:
    from .ring1 import runner as r1
    if a.action == "fetch":
        from .ring1.fetch import fetch_all
        fetch_all(Path(a.raw), [x for x in a.sets.split(",") if x])
    elif a.action == "build":
        from .ring1.data import write_set
        from .ring1.sets import build_all, check_budget
        built = build_all(Path(a.raw), a.sets.split(","), seed=a.seed, budget=a.budget)
        for name, profiles in built.items():
            for s in profiles.values():
                d = write_set(s, Path(a.out))
                warn = f"  WARN {'; '.join(s.meta['warnings'])}" if s.meta.get("warnings") else ""
                print(f"{s.profile:8} {name:11} {len(s.corpus):6} docs {len(s.queries):5} queries "
                      f"{s.chars():>11,} chars -> {d}{warn}")
        total = check_budget([p["internal"] for p in built.values()], a.budget)
        print(f"internal profile: {total:,} characters (budget {a.budget:,})")
    elif a.action == "run":
        from .harness.adapter import load_adapter
        adapter = load_adapter(a.adapter, a.adapter_config)
        cfg = r1.Ring1Config(root=Path(a.root), profile=a.profile, out=Path(a.out),
                             sets=tuple(x for x in a.sets.split(",") if x), k=a.k, concurrency=a.concurrency,
                             ready_poll_s=a.ready_poll, skip_load=a.skip_load, label=a.label, seed=a.seed,
                             previous=Path(a.previous) if a.previous else None, limit_queries=a.limit_queries)
        print(r1.run(cfg, adapter))
    elif a.action == "report":
        d = Path(a.dirs[0])
        run = json.loads((d / "run.json").read_text(encoding="utf-8"))
        result = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
        cmp_path = d / "compare.json"
        comparison = json.loads(cmp_path.read_text()) if cmp_path.exists() else None
        md = r1.report_markdown(run, result, comparison, r1.load_references(Path(a.references) if a.references else None))
        (d / "report.md").write_text(md)
        print(md)
    elif a.action == "compare":
        if len(a.dirs) != 2:
            raise SystemExit("compare needs two run directories")
        cmp_ = r1.compare_runs(Path(a.dirs[0]), Path(a.dirs[1]))
        print(json.dumps(cmp_, indent=2) if a.json else r1.compare_markdown(cmp_))
    elif a.action == "repeat-check":
        if len(a.dirs) != 2:
            raise SystemExit("repeat-check needs two run directories")
        res = r1.repeat_check(Path(a.dirs[0]), Path(a.dirs[1]))
        print(json.dumps(res, indent=2))
        if not res["stable"]:
            sys.exit(1)


def _cmd_brainset(a: argparse.Namespace) -> None:
    from .brainset import questions as bq
    from .brainset import score as bs
    out = Path(a.out)
    qpath = out / "questions.jsonl"
    if a.action == "questions":
        labels = bq.labelled_contracts(a.built, tuple(a.splits.split(",")))
        qs = bq.list_questions(labels)
        bq.write_questions(qs, set(labels), qpath)
        print(f"{len(qs)} questions over {len(labels)} labelled contracts -> {qpath}")
        return
    if a.action == "azure-load":
        from .brainset.azure import PassageIndex
        from .corpus import read_corpus
        idx = _brainset_index(a)
        docs = [{"id": d.id, "title": d.title, "text": d.text} for d in read_corpus(Path(a.built) / "corpus.jsonl")]
        idx.reset()
        print(f"{len(docs)} contracts, {idx.upsert(docs)} passages in index {idx.index}")
        return
    if a.action == "azure-run":
        from .brainset.azure import AZURE_SYSTEM, answer_all
        from .harness import llm
        scope, qs = bq.read_questions(qpath)
        if a.limit:
            qs = qs[:a.limit]
        answers = answer_all(qs, llm.from_spec(a.model), AZURE_SYSTEM, _brainset_index(a).tools(),
                             workers=a.workers, max_input_tokens=a.max_input_tokens)
        apath = out / "answers-azure.jsonl"
        apath.write_text("".join(json.dumps(x) + "\n" for x in answers))
        a.answers, a.name = str(apath), a.name or "Azure AI Search + model"
    if a.action in ("azure-run", "score"):
        scope, qs = bq.read_questions(qpath)
        name = a.name or Path(a.answers).stem
        res = bs.score(qs, bs.read_answers(a.answers), scope, name)
        (out / "scored").mkdir(parents=True, exist_ok=True)
        (out / "scored" / f"{_slug(name)}.json").write_text(json.dumps(res, indent=1))
        print(json.dumps({"system": name, **res["summary"]}))
        return
    if a.action == "compare":
        runs = {}
        for f in sorted((out / "scored").glob("*.json")):
            r = json.loads(f.read_text())
            runs[r["system"]] = r
        if len(runs) < 2:
            raise SystemExit("compare needs at least two scored systems in <out>/scored")
        cmp = bs.compare(runs)
        (out / "compare.json").write_text(json.dumps(cmp, indent=1))
        (out / "compare.md").write_text(bs.markdown(cmp))
        print(bs.markdown(cmp))


def _slug(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "system"


def _brainset_index(a: argparse.Namespace):
    import os
    import tomllib
    from .brainset.azure import INDEX, PassageIndex
    with open(a.azure_config, "rb") as f:
        c = tomllib.load(f)
    if "api_key" in c:
        raise SystemExit("put the admin key in an environment variable (api_key_env), not in the config file")
    return PassageIndex(endpoint=c["endpoint"], api_key=os.environ.get(c.get("api_key_env", "AZURE_SEARCH_API_KEY"), ""),
                        index=c.get("brainset_index", INDEX), api_version=c.get("api_version", "2026-04-01"))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="fullshift", description="Full Shift benchmark tools")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download verified datasets")
    f.add_argument("pack")
    f.add_argument("--raw", default="data/raw")
    f.add_argument("--sources", default="cuad,openlegaldata,bsard")
    f.add_argument("--old-config", default="dump-20260520",
                   help="Open Legal Data dump; add -1k for a small sample")
    f.add_argument("--keep-pdfs", action="store_true", help="also extract CUAD's original PDFs")
    f.set_defaults(fn=_cmd_fetch)

    b = sub.add_parser("build", help="build corpus and job cards")
    b.add_argument("pack")
    b.add_argument("--raw", default="data/raw")
    b.add_argument("--out", default=None)
    b.add_argument("--sealed-out", default=None, help="where sealed jobs go (default sealed/<pack>)")
    b.add_argument("--seed", type=int, default=2027)
    b.add_argument("--include-non-commercial", action="store_true")
    b.add_argument("--field-map", action="append", default=[], metavar="FIELD=KEY")
    b.add_argument("--max-cases", type=int, default=5000)
    b.add_argument("--per-category-cap", type=int, default=120)
    b.add_argument("--per-job-cap", type=int, default=200)
    b.set_defaults(fn=_cmd_build)

    v = sub.add_parser("validate", help="check built jobs against the corpus")
    v.add_argument("built")
    v.add_argument("--sealed", default=None)
    v.set_defaults(fn=_cmd_validate)

    s = sub.add_parser("stats", help="print counts from a build manifest")
    s.add_argument("built")
    s.set_defaults(fn=_cmd_stats)

    c = sub.add_parser("catalogue", help="print a pack's job catalogue")
    c.add_argument("pack")
    c.set_defaults(fn=_cmd_catalogue)

    i = sub.add_parser("inspect", help="show keys of the first records of a JSON Lines file")
    i.add_argument("file")
    i.add_argument("-n", type=int, default=2)
    i.set_defaults(fn=_cmd_inspect)

    sc = sub.add_parser("schema", help="print the job card JSON Schema")
    sc.set_defaults(fn=_cmd_schema)

    ss = sub.add_parser("sample-size", help="jobs needed to detect a difference between two systems")
    ss.add_argument("--diff", type=float, required=True)
    ss.add_argument("--discordance", type=float, default=0.2)
    ss.add_argument("--alpha", type=float, default=0.05)
    ss.add_argument("--power", type=float, default=0.8)
    ss.set_defaults(fn=_cmd_sample_size)

    r = sub.add_parser("run", help="run a system on job cards and write its responses")
    r.add_argument("--built", default="data/built/legal")
    r.add_argument("--adapter", required=True,
                   help="bm25, null, oracle, gaming:<name>, an http(s) URL, or package.module:Class")
    r.add_argument("--adapter-config", default=None, help="config file passed to Class.from_config")
    r.add_argument("--split", default="dev", help="comma-separated: dev, validation, sealed")
    r.add_argument("--sealed", default=None, help="sealed directory (holds jobs.jsonl)")
    r.add_argument("--out", default="results")
    r.add_argument("--mode", default="product", choices=["product", "component"])
    r.add_argument("--answerer", default=None, help="component mode: anthropic:<model> or openai:<model>@<url>")
    r.add_argument("--seed", type=int, default=2027)
    r.add_argument("--concurrency", type=int, default=4)
    r.add_argument("--timeout", type=float, default=120.0)
    r.add_argument("--freshness-delay", type=float, default=900.0)
    r.add_argument("--ready-poll", type=float, default=10.0)
    r.add_argument("--jobs", default="", help="only these jobs, e.g. L-08,L-09")
    r.add_argument("--per-job", type=int, default=None, help="at most this many cards per job")
    r.add_argument("--skip-load", action="store_true", help="the system already holds this corpus")
    r.add_argument("--label", default="")
    r.set_defaults(fn=_cmd_run)

    sco = sub.add_parser("score", help="score a run's responses")
    sco.add_argument("run_dir")
    sco.add_argument("--built", default=None)
    sco.add_argument("--sealed", default=None)
    sco.set_defaults(fn=_cmd_score)

    rep = sub.add_parser("report", help="write report.json and report.md for a scored run")
    rep.add_argument("run_dir")
    rep.add_argument("--resamples", type=int, default=2000)
    rep.add_argument("--sealed", default=None)
    rep.set_defaults(fn=_cmd_report)

    cmp_ = sub.add_parser("compare", help="paired comparison of two scored runs")
    cmp_.add_argument("run_a")
    cmp_.add_argument("run_b")
    cmp_.add_argument("--name-a", default=None)
    cmp_.add_argument("--name-b", default=None)
    cmp_.add_argument("--resamples", type=int, default=2000)
    cmp_.add_argument("--on", default="pass", choices=("pass", "answer_right", "sources_right"),
                      help="sourced_answer jobs: compare one half of the rule instead of the pass")
    cmp_.add_argument("--out", default=None)
    cmp_.set_defaults(fn=_cmd_compare)

    sv = sub.add_parser("serve", help="serve an adapter over the HTTP protocol")
    sv.add_argument("--adapter", required=True)
    sv.add_argument("--adapter-config", default=None)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8080)
    sv.set_defaults(fn=_cmd_serve)

    r1 = sub.add_parser("ring1", help="ring 1: retrieval components (docs/11-ring1.md)")
    r1.add_argument("action", choices=["fetch", "build", "run", "report", "compare", "repeat-check"])
    r1.add_argument("dirs", nargs="*", help="run directories for report, compare, repeat-check")
    r1.add_argument("--raw", default="data/raw/ring1")
    r1.add_argument("--out", default=None, help="build: data/ring1; run: results/ring1")
    r1.add_argument("--root", default="data/ring1", help="built sets")
    r1.add_argument("--sets", default="", help="comma-separated; default all")
    r1.add_argument("--seed", type=int, default=2027)
    r1.add_argument("--budget", type=int, default=15_000_000, help="max characters of the internal profile")
    r1.add_argument("--profile", choices=["internal", "public"], default="internal")
    r1.add_argument("--adapter", default="ring1-bm25")
    r1.add_argument("--adapter-config", default=None)
    r1.add_argument("--k", type=int, default=50)
    r1.add_argument("--concurrency", type=int, default=4)
    r1.add_argument("--ready-poll", type=float, default=10.0)
    r1.add_argument("--skip-load", action="store_true", help="internal: the system already holds these sets")
    r1.add_argument("--previous", default=None, help="internal: compare with this earlier run")
    r1.add_argument("--limit-queries", type=int, default=None, help="smoke test: first N queries per set")
    r1.add_argument("--references", default=None, help="report: JSON of checked published numbers")
    r1.add_argument("--label", default="")
    r1.add_argument("--json", action="store_true", help="compare: print the comparison as JSON")
    r1.set_defaults(fn=_cmd_ring1)

    bset = sub.add_parser("brainset", help="Brain set: list and count questions over contracts (docs/12-brainset.md)")
    bset.add_argument("action", choices=["questions", "azure-load", "azure-run", "score", "compare"])
    bset.add_argument("--built", default="data/built/legal")
    bset.add_argument("--out", default="results/brainset")
    bset.add_argument("--splits", default="dev,validation", help="open splits only; sealed is refused")
    bset.add_argument("--azure-config", default=None, help="TOML: endpoint, api_key_env, optional brainset_index")
    bset.add_argument("--model", default=None, help="azure-run: anthropic:<model> or openai:<model>@<base_url>")
    bset.add_argument("--answers", default=None, help="score: answers.jsonl of a system")
    bset.add_argument("--name", default=None, help="score: the system's name in the table")
    bset.add_argument("--workers", type=int, default=4)
    bset.add_argument("--limit", type=int, default=None, help="azure-run: first N questions (they are in random order)")
    bset.add_argument("--max-input-tokens", type=int, default=None, help="azure-run: stop asking past this estimate")
    bset.set_defaults(fn=_cmd_brainset)

    a = p.parse_args(argv)
    if getattr(a, "cmd", None) == "ring1" and a.out is None:
        a.out = "data/ring1" if a.action == "build" else "results/ring1"
    a.fn(a)


if __name__ == "__main__":
    main()
