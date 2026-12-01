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

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
