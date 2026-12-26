# 11. Ring 1: retrieval components

Ring 1 measures one thing: does the system put the right document near the top?
It uses public retrieval sets with relevance judgements, scored the way the
information retrieval literature scores them, so a number here can be set next
to a published one. Rings 2 (real jobs, the packs in this repository) and 3
(a customer's own files) build on it.

## 11.1 Sets

| Set | Language | Unit | Internal profile | Public profile | Licence |
| --- | --- | --- | --- | --- | --- |
| GermanQuAD | de | passage | 300 train questions over their passages + 500 other train passages | all 2,204 test questions over the 474 test passages | CC BY 4.0 |
| LegalQuAD | de | court decision | a fixed 40 % slice of the queries (no train split exists) | all queries; overlap with the slice is stated in the report | see source |
| SQuAD v1.1 | en | paragraph | 300 train questions from 15 train articles, over all paragraphs of those articles | 500 validation questions over all ~2,000 validation paragraphs | CC BY-SA 4.0 |
| CUAD contract finding | en | contract | 30 contracts | 60 other contracts | CC BY 4.0 |

CUAD contract finding: a query asks for contracts that hold a kind of clause.
One query is CUAD's own description of the category, one is the short form a
lawyer would type. A contract is relevant when CUAD's lawyers marked at least
one clause of that category in it. Only categories present in 5 % to 40 % of
the 510 contracts are used, so a query neither hits almost every contract nor
almost none. Metadata categories (parties, dates, document name) are left out.

Every sample uses seed 2027. Counts the literature reports are checked at build
time and a mismatch is written to `meta.json` and the report. The internal
profile is capped at 15 million characters, so a run stays a matter of hours on
a production system.

Teams can add their own set in BEIR form (`corpus.jsonl`, `queries.jsonl`,
`qrels/test.tsv`) with `fullshift.ring1.sets.build_local`. Such a set is
internal only. Two fields of its `meta.json` change how it is treated:
`"own_titles": true` passes each document's own `title` and `path` from
`corpus.jsonl` to the system (for a set about document names), and
`"in_mean": false` reports the set but leaves it out of the mean of sets and
of "all sets" in a comparison.

## 11.2 Metrics

Per query: **nDCG@10** (graded gain, log2 discount), **Recall@50** and
**MRR@10**, as `trec_eval` computes them (tests check against `pytrec_eval`).
The ranking is read at document level: a system that returns passages gets each
document counted once, at its first position. Means come with a 95 % percentile
bootstrap interval over queries (2,000 resamples, seed 2027). A comparison of
two runs is paired by query: mean difference, its interval, and how many
queries got better or worse.

Recall is cut at 50 because 50 is the most documents some systems return per
query; every system is asked for exactly 50 (`k`).

Queries with no relevant document are kept out of the metrics and reported
apart (how many returned nothing).

## 11.3 Two profiles

| | internal | public |
| --- | --- | --- |
| Purpose | track a system across versions | numbers for publication |
| Queries | train or dev slices | official test or validation queries |
| Knowledge base | one kept base holding every internal set | emptied before each set; only that set is loaded |
| Order per set | load once, run all sets | wipe → check empty → load → wait until ready → run |
| Compared with | the previous internal run (`--previous`) | published numbers (`--references`) |
| Publishable | never | only if the empty check passed and no query limit was set |

Public queries are never used to tune a system. The internal profile exists so
that tuning has its own queries.

The internal queries are split once into a tuning half and a check half by a
fixed rule on the query id: the first byte of `sha256(query id)` even is the
tuning half, odd the check half (`fullshift.ring1.runner.query_half`). Values
are chosen on the tuning half and confirmed on the check half, so that many
tried values do not fit the queries they are judged on. A comparison of two
internal runs shows every set and all sets together, for all queries and for
each half, each with its paired 95 % interval.

A public run calls the adapter's `wipe()` and `verify_empty()` before every
set. If `verify_empty()` reports documents left, the run stops. An adapter
without `verify_empty()` still runs, but the report marks the run as not
publishable.

## 11.4 Adapters

Ring 1 sends one job type, `rank`:

```json
{"run_job_id": "r1-squad-123", "job_type": "rank",
 "input": {"query": "...", "k": 50, "set": "squad", "language": "en"}}
```

and reads `{"job_type": "rank", "response": {"documents": ["squad--<id>", ...]}}`,
best first. A system that only offers `lookup` is run with `lookup` and its
passages are mapped to documents. Document ids carry the set name
(`<set>--<id>`), titles are the id, so no title adds words the text does not
hold (except in a set with `own_titles`, section 11.1). Rankings that name documents of another set (internal profile) are
dropped before scoring.

Optional calls for the public profile: `wipe() -> {"ok": bool, ...}` and
`verify_empty() -> {"ok": bool, ...}`. An adapter may report the server's own
timings in `trace.server_ms` (name to milliseconds); the report and
`metrics.json` give the median, the 95th percentile and the maximum of each.

**Azure AI Search** (`ring1-azure-search`, `fullshift/ring1/azure_search.py`) is the first other system. It is set
up as a customer would set it up in an afternoon. One index holds every document, with a `de.microsoft` and an
`en.microsoft` content field. It runs in two modes: `bm25` (full-text search) and `semantic` (Azure's semantic ranker
re-ranks the top 50). `wipe()` deletes and re-creates the index; `verify_empty()` reads `$count`. The config file
names the endpoint, the index, the mode and the environment variable that holds the admin key. The key itself never
goes into a file:

```toml
endpoint    = "https://<service>.search.windows.net"
index       = "fullshift-ring1"
mode        = "semantic"                # or "bm25"
api_key_env = "AZURE_SEARCH_API_KEY"
```

Run it on the public profile with `--adapter ring1-azure-search --adapter-config azure-search.toml`, then
`fullshift ring1 compare` it against another system's public run.

The floor is `ring1-bm25`: Okapi BM25 (k1 0.9, b 0.4) over whole documents,
lower case, stop words and Snowball stemming for German and English (extra
`ring1`).

## 11.5 Commands

```bash
pip install -e '.[hf,ring1]'
fullshift ring1 fetch                      # data/raw/ring1, never committed
fullshift ring1 build                      # data/ring1/{internal,public}/<set>/

fullshift ring1 run --profile internal --adapter ring1-bm25
fullshift ring1 run --profile internal --adapter <yours> --previous results/ring1/<earlier run>
fullshift ring1 run --profile public --adapter <yours>   # wipes the system before each set

fullshift ring1 report results/ring1/<run> --references refs.json
fullshift ring1 compare results/ring1/<a> results/ring1/<b>
fullshift ring1 repeat-check results/ring1/<a> results/ring1/<b>
```

`compare` prints the paired comparison as Markdown (`--json` for the raw
numbers): per set and over all sets, for internal runs also per half, and the
p50 and p95 query time of both runs.

`repeat-check` compares two runs of the same system on the same data. They
must rank alike: a difference means queries leave state behind (stored query
vectors, feedback, caches) and the system learns from the benchmark. It exits
non-zero when the top 10 of any query changed.

`--references` takes a JSON file `{set: [{system, metric, value, source}]}`.
Only numbers someone has read in a paper or leaderboard belong there, with the
table they came from; they are shown as context, not as a paired comparison.

Benchmarks are run by hand. The `data-check` workflow only downloads the
sources, builds both profiles and prints their counts.

Each run writes `rankings.jsonl` (per query: ranking, the query's wall time
`latency_ms`, server timings, the system's own per-document scores when its
trace carries `scores` as `[{"doc": id, ...}]`, errors), `metrics.json`
(including p50, p90, p95 and p99 query time per set and over all queries),
`run.json` (system info, set fingerprints, wipe and load events, configuration)
and `report.md`.
