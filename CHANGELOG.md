# Changelog

## Unreleased

- New job type `sourced_answer` (docs/06-pass-rules.md 6.9): a free-text answer
  with named sources, scored by fixed rules on expected and forbidden values,
  lists, counts and "nothing found"; answer and sources are recorded apart, and
  `fullshift compare --on answer_right` compares on the answer alone.
- Reports show cost and calls per run and per job where a system reports `usage`.
- An adapter that raises `TimeoutError` is recorded as `timeout`, not `error`;
  `usage` on the exception of a failed job is recorded with it.
- Ring 1 (docs/11-ring1.md): public retrieval sets (GermanQuAD, LegalQuAD,
  SQuAD, CUAD contract finding) scored with nDCG@10, Recall@50 and MRR@10;
  internal and public profiles; a BM25 floor and an Azure AI Search adapter.
  A team's own set may pass its documents' titles and paths (`own_titles`) and
  stay out of the mean of sets (`in_mean`); a system's own timings are summed
  up per run.
- Brain set (docs/12-brainset.md): list and count questions over the CUAD
  contracts, exact and threshold scoring, and an Azure AI Search + language
  model baseline.
- Ring 1: a fixed split of the internal queries into a tuning and a check half
  (first byte of `sha256(query id)` even or odd); `ring1 compare` and the run
  report show all queries, all sets pooled and each half with paired intervals,
  and the p50 and p95 query time of both runs. `ring1 compare` prints Markdown
  (`--json` for the numbers). Runs report p95 query time and keep a system's
  per-document scores from its trace (`scores`) in `rankings.jsonl`. Sets with
  `in_mean: false` stay out of "all sets".
- Legal build: court decisions from the full Open Legal Data dump are now
  reservoir-sampled (at most `--max-cases` cited and `--max-cases` other
  decisions in memory, only the fields used). Before, every decision citing a
  selected book was held in memory; memory use on the full dump is now bounded. Progress is printed every 50,000 decisions and every million citations.

## 0.3.0 (2026-12-01)

The evaluation harness (docs/10-harness.md). Jobs and builders unchanged.

- `fullshift run`, `score`, `report`, `compare`, `serve`.
- Adapter protocol as a Python class and over HTTP; systems receive only the
  job type and its input (never card ids, gold or splits), and of documents
  only id, path, title, text and language. Freshness jobs reach a system as
  answer jobs.
- Scorer implementing docs/06-pass-rules.md, with an offset map from
  normalised to original text (`fullshift/textmatch.py`).
- Reports: pass rate and critical-error rate with cluster-bootstrap intervals,
  per track, job and slice; paired comparison with exact McNemar test.
- Adapters: oracle, null, BM25 (open baseline), six gaming adapters; component
  mode with a reference answerer (Anthropic or any chat-completions server).
- Sealed jobs: records written only to the sealed directory; reports show
  track-level numbers only.
- Tests: every pass rule and error name; oracle passes every job; null passes
  exactly the empty answers; every gaming adapter fails where it must.
- `data-check` runs these checks on the real datasets.

## 0.2.0 (2026-12-01)

Jobs and builders unchanged; the contract with an evaluation harness is now complete.

- Licence: Apache License 2.0 for code and documentation, NOTICE, names and
  results policy (TRADEMARKS.md), CONTRIBUTING.md with DCO sign-off, SPDX headers.
- Pass rules made exact: tokens, token F1, offsets after normalisation,
  numbers, whole-word matching; passages over 3,000 characters cannot hit a
  span; each piece of evidence counts once in precision; up to 3 values per
  field; `not_found` status for answers; error names; responses that cannot
  be scored.
- `docs/response.schema.json`: what a system returns for each job type.
- `docs/10-harness.md`: proposed harness (adapter protocol, modes, run
  protocol, records, statistics, acceptance tests). Not built.
- `fullshift validate` checks that document ids and paths are unique.

## 0.1.0 (2026-12-01)

First version: the legal pack (a 25-lawyer firm).

- Job card format with validation and JSON Schema; six job types (lookup,
  extract_fields, compare, answer, list, freshness).
- Keyed dev / validation / sealed split by source group; sealed jobs written
  outside the repository.
- Legal pack catalogue of 14 jobs; 9 built from verified data:
  - CUAD: L-02 precedent clauses, L-04 due-diligence checklist, L-06 conflict
    check, L-07 comparison across contracts, L-08 answer with a quote, L-09 not
    in the file, L-12 contract changes.
  - Open Legal Data: L-01 statute and decision lookup (German), L-11 decisions
    citing a provision.
  - BSARD: L-01 French citizen questions (non-commercial, opt-in).
- `fullshift` command: fetch, build, validate, stats, catalogue, inspect,
  schema, sample-size.
- Workflows: unit tests; data-check that downloads the real datasets on
  GitHub, builds the pack and validates every gold span.
- Documentation of method, job card, legal pack, datasets, building, pass
  rules, governance, extending and status.
