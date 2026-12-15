# Full Shift

**A benchmark of real knowledge-work jobs for company knowledge systems.**

Full Shift asks whether a system can do what people in a company actually do
with their files: find the right provision, fill a due-diligence checklist,
check every contract for a client's name, answer with the exact clause, say
"not in the file" when it isn't, and keep up when a contract changes. Every
item is a job someone does every week, with a pass rule anyone can check.

It is maintained by Knovas GmbH and designed to be fair to every system,
including ours: real data with expert or authority answers, a sealed test
nobody tunes against, and published losses as well as wins.
[docs/01-method.md](docs/01-method.md) explains how.

## Status: legal pack and harness v0.3

The first pack is a fictional 25-lawyer law firm whose files are real legal
documents. 9 of its 14 jobs are built from verified data; 5 are defined with a
data plan. The evaluation harness runs any system on the jobs, scores the
answers by the published pass rules and reports the results with intervals
([docs/10-harness.md](docs/10-harness.md)).

| Job | Track | Data | Status |
| --- | --- | --- | --- |
| L-01 Find the provision or decision | T1 Retrieval | Open Legal Data (DE), BSARD (FR) | built |
| L-02 Find our precedent clause | T1 Retrieval | CUAD | built |
| L-03 Register incoming court mail | T2 Messy documents | rendered scans | planned |
| L-04 Due-diligence checklist | T2 Messy documents | CUAD | built |
| L-05 Mandate timeline | T3 Multi-source | partner data | planned |
| L-06 Conflict check | T3 Multi-source | CUAD | built |
| L-07 Compare terms across contracts | T3 Multi-source | CUAD | built |
| L-08 Answer with a quote | T4 Grounded answers | CUAD | built |
| L-09 Not in the file | T4 Grounded answers | CUAD | built |
| L-10 Deadline list | T5 Structured knowledge | partner data | planned |
| L-11 Which decisions cite this provision | T5 Structured knowledge | Open Legal Data citations | built |
| L-12 A contract changes | T6 Freshness | CUAD, edited | built |
| L-13 Facts summary for a memo | T7 Agent access | Open Legal Data | planned |
| L-14 Monday morning load | T8 Operations | reuses L-01, L-02, L-08 | planned |

What is verified on the real data, and what is not yet: [docs/09-status.md](docs/09-status.md).

## Quick start

```bash
python -m pip install -e '.[hf]'          # Python 3.11+
export HF_TOKEN=...                        # Hugging Face account that accepted the Open Legal Data terms
fullshift fetch legal                      # downloads CUAD, Open Legal Data, BSARD into data/raw
export FULLSHIFT_SEAL_KEY=...              # the benchmark owner's secret (see docs/07-governance.md)
fullshift build legal                      # data/built/legal (corpus, dev, validation) + sealed/legal
fullshift validate data/built/legal --sealed sealed/legal
fullshift stats data/built/legal

fullshift run --adapter bm25 --split dev     # run a system (here the open BM25 baseline)
fullshift score results/<run-id>             # score its answers by docs/06-pass-rules.md
fullshift report results/<run-id>            # report.md with pass rate, critical errors, intervals
```

Any system joins through an adapter: a Python class or an HTTP service with six
calls ([docs/10-harness.md](docs/10-harness.md) 10.4).

Nothing downloaded or built is ever committed: `data/`, `sealed/` and
`results/` are git-ignored, and sealed jobs never leave the benchmark owner's
machine.

## Documentation

| Page | What it covers |
| --- | --- |
| [01 Method](docs/01-method.md) | Claims and evidence, data tiers, tracks, pass or fail, sample sizes, splits, fairness, threats to validity |
| [02 Job card](docs/02-job-card.md) | Every field of a benchmark item, job types, severity, licence classes ([schema](docs/jobcard.schema.json)) |
| [03 Legal pack](docs/03-legal-pack.md) | The firm, and how each of the 14 jobs is built from real data |
| [04 Datasets](docs/04-datasets.md) | Data cards: CUAD, Open Legal Data, BSARD |
| [05 Building](docs/05-building.md) | Fetch, build, validate, outputs, format changes |
| [06 Pass rules](docs/06-pass-rules.md) | Precise pass rules for every job type: the contract with any evaluation harness |
| [07 Governance](docs/07-governance.md) | Benchmark owner, seal key, pre-registration, versions, licences, release checklist |
| [08 Extending](docs/08-extending.md) | Adding jobs, job types and packs |
| [09 Status](docs/09-status.md) | What is built, what is verified on real data, open points |
| [10 Harness](docs/10-harness.md) | Adapter protocol, modes, run protocol, records, statistics, acceptance tests ([response schema](docs/response.schema.json)) |
| [11 Ring 1](docs/11-ring1.md) | Retrieval components: public sets, nDCG@10 / Recall@50 / MRR@10, internal and public profiles, wipe and empty check |
| [12 Brain set](docs/12-brainset.md) | List and count questions over contracts ("every contract with clause X under law Y"), exact and threshold scoring, Azure AI Search + model baseline |

## Repository layout

```
fullshift/
  jobcard.py            job card, validation, JSON Schema
  build.py              shared build machinery, sources, manifest
  splits.py             keyed dev / validation / sealed assignment
  validate.py           checks every job against the corpus
  fetch.py              downloads the verified datasets
  stats.py              sample-size arithmetic
  textmatch.py          normalisation, tokens and matching of the pass rules
  cli.py                the fullshift command
  harness/
    adapter.py          the adapter protocol (Python and HTTP), loading adapters
    runner.py           runs a system on job cards, writes responses
    score.py            the pass rules of docs/06-pass-rules.md
    report.py           pass rates, intervals, comparisons
    baselines.py        oracle, null and BM25 adapters
    gaming.py           adapters that try to cheat (CI checks they fail)
    grounded.py         numbered passages, quote check (shared by answerers)
    answerer.py, llm.py component mode: the reference answerer and its model clients
  packs/legal/
    pack.toml           the firm, its folders and personas
    catalogue.toml      the 14 jobs: real job, track, pass rule, status
    cuad.py             L-02, L-04, L-06, L-07, L-08, L-09, L-12
    openlegaldata.py    L-01 (German), L-11
    bsard.py            L-01 (French, non-commercial)
  ring1/                Ring 1: public retrieval sets, nDCG@10 / Recall@50 / MRR@10, BM25 floor, Azure AI Search adapter
  brainset/             Brain set: list and count questions, scoring, Azure AI Search + model baseline
tests/                  unit tests on synthetic format fixtures
.github/workflows/      tests; data-check builds the pack from the real datasets on GitHub
```

## Data licences

The benchmark uses third-party datasets under their own licences: CUAD (CC BY
4.0), Open Legal Data (ODbL 1.0, share-alike), BSARD (CC BY-NC-SA 4.0,
non-commercial: internal use only unless the authors agree). Every job card
records its sources and licence class. See [docs/04-datasets.md](docs/04-datasets.md).

## Licence

Code and documentation: [Apache License 2.0](LICENSE). Copyright 2026 Knovas
GmbH; keep the [NOTICE](NOTICE) file in copies and derivative works.

The names "Full Shift" and "Knovas" are not licensed. You may say you ran
Full Shift and publish self-run results; "verified" or sealed-test results
come only from the benchmark owner. See [TRADEMARKS.md](TRADEMARKS.md).
Contributions: [CONTRIBUTING.md](CONTRIBUTING.md).

Datasets keep their own licences (above), whatever the licence of this repository.
