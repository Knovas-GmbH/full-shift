# 10. Evaluation harness (proposal)

**Status: proposal of 1 December 2026, for discussion. Nothing on this page is
built yet.** Once agreed, an engineer or a coding agent can build the harness
from this page, [06-pass-rules.md](06-pass-rules.md) and
[response.schema.json](response.schema.json).

## 10.1 What the harness must do

1. Run any system (ours, a competitor's, an open baseline) on the same jobs in
   the same way.
2. Let anyone rerun a system and rescore published results; let the benchmark
   owner run sealed jobs without revealing them.
3. Score exactly by [06-pass-rules.md](06-pass-rules.md) and report the way
   [01-method.md](01-method.md) requires (claim rungs, intervals, critical errors).

## 10.2 Recommendation

A small runner in this repository, built around a language-neutral adapter
protocol. Three separate steps each write one file:

```
job cards + corpus
      │
      ▼
fullshift run ──────► responses.jsonl ──► fullshift score ──► scores.jsonl ──► fullshift report ──► report.json, report.md
      │  adapter protocol (HTTP + JSON, or a Python class)
      ▼
 any system: open baselines · commercial APIs · MCP servers · UI-only systems (operator)
```

- **Systems plug in through adapters.** An adapter translates five calls into
  a system's own API. Anyone can write one, in any language.
- **Scoring is offline and deterministic.** A responses file is enough to check
  any published number, so results can be audited without access to the
  system.
- **Running and scoring are separate.** Vendors can run their own system and
  hand over responses; the owner rescores them. Sealed jobs never leave the owner.

## 10.3 Why not build on an existing framework

| Framework | Good at | Why not the core |
| --- | --- | --- |
| Inspect (UK AI Security Institute) | Language-model evaluations: logs and viewer, many model providers, sandboxes for agents | Built around a model answering prompts. Knowledge systems need loading, readiness checks, change replay and our rule-based scoring. Use it for T7 agent jobs and for the language-model judge, not as the core. |
| MTEB, BEIR, ir-measures | Retrieval datasets and metrics | Retrieval models only; no products, answers or freshness. Export T1 jobs in BEIR format so the retrieval community can run them. |
| RAGAS, DeepEval, promptfoo and similar | Quick internal diagnostics | Their main metrics are scored by a language model (faithfulness, relevance). That is contestable in a public comparison and contradicts "No receipts, no points". Internal use only. |
| lm-evaluation-harness, HELM | Model benchmarks | No corpus, no system lifecycle. |

## 10.4 Adapter protocol

HTTP and JSON are the reference, so an adapter can run as a container next to
the system it wraps. A Python base class with the same calls serves in-process
adapters.

| Call | HTTP | Content |
| --- | --- | --- |
| info | `GET /info` | System name, vendor, version, mode (10.5), settings, link to the documentation of the setup used, stated indexing delay in seconds, job types supported |
| reset | `POST /reset` | Empty the knowledge base: a fresh tenant, index or site |
| upsert | `POST /documents` | A batch of documents: `id`, `path`, `title`, `text`, `lang`; optionally `file` (the original file) for systems that read files themselves |
| delete | `POST /documents/delete` | A list of document ids |
| ready | `GET /ready` | `{"ready": true}` when every accepted change is searchable; HTTP 501 when the system cannot tell |
| run | `POST /run` | `{"run_job_id", "job_type", "input"}`; returns an object following [response.schema.json](response.schema.json) |

**What an adapter may see.** Only `run_job_id`, `job_type` and the card's
`input`. Never the card's `id` or `job` (the id names the job, and L-09 means
"not in the file"), nor `gold`, `pass_rule`, `pass_params`, `severity`,
`difficulty`, `group`, `split` or `tier`. `run_job_id` is an HMAC of the card
id under a random per-run key, so ids cannot be linked across runs. Adapters
receive documents only through `upsert`; in sealed runs they run where the job
files are not readable.

**Freshness jobs look like answer jobs.** The harness applies a freshness
job's `changes` itself, through `upsert` and `delete`, and sends the adapter
`job_type: "answer"` with only `question` and `k`. A system must not be able
to tell that a question follows a change.

**Mapping references.** The harness gives every adapter the document index
(`id`, `path`, `title` from `corpus.jsonl`). The adapter maps what the system
reports (a file path, a URL to the uploaded file, a title) to document ids and
keeps the original in `source_ref`. Paths are unique; `fullshift validate`
checks this.

**Free-text systems.** Systems that only answer in prose get the job through
fixed, published prompt templates, one per job type, the same for every such
system. Their answers are turned into the response format by fixed rules:

- Text in quotation marks or block quotes becomes a citation. It is attributed
  to the source the system linked; with several sources, to the linked
  document in which it stands, otherwise to the first link.
- The status is `not_found` when the system says the files do not contain the
  answer. Where the system does not state this in a structured way, a
  language-model judge decides this one question only: a model none of the
  compared systems uses, at temperature 0, with a published prompt, and people
  check 10% of its verdicts ([01-method.md](01-method.md) 1.8).
- Lists of documents are read from the sources the system linked.

## 10.5 Modes

| Mode | What differs between systems | What it shows |
| --- | --- | --- |
| Product | Everything: each system end to end with its own language model, prompts and settings, in the setup its documentation recommends | What a client gets |
| Component | Only the knowledge layer. Each system answers lookups; one reference answerer (one fixed language model, temperature 0, published prompts) turns the top `input.k` passages into answers, field values, cells and lists for every system alike | What the knowledge layer contributes |
| Closed book | Nothing: the reference answerer with no passages | How much a model answers from memory ([01-method.md](01-method.md) 1.9) |

Every published result names its mode.

## 10.6 Run protocol

1. **Preflight.** Record the benchmark version, `manifest.json` (input hashes,
   seal-key fingerprint), the system's `info`, the adapter and harness
   versions, the run seed, timeouts, concurrency, the machine and the start time.
2. **Load.** `reset`, then `upsert` every document in corpus order, in batches
   of 100. Poll `ready` every 10 seconds; on 501, wait the stated indexing
   delay. Record the load time and any cost reported.
3. **Static jobs.** Every job except freshness, in an order shuffled with the
   run seed. Concurrency 4 by default, set per system and recorded; timeout 120
   seconds per job; one retry on transport errors only ([06-pass-rules.md](06-pass-rules.md) 6.8).
4. **Freshness jobs.** After all static jobs. In batches of jobs that touch
   different documents: apply all changes, wait, ask all questions, restore,
   wait until ready. The pass is judged at a pre-registered delay after the
   changes are accepted (default 15 minutes, or `ready` if sooner). Optional
   probes at 1, 5 and 60 minutes and 24 hours give a time-to-fresh curve.
5. **Close.** Record the end time and the count of jobs without a valid response.

## 10.7 Records

Each run writes `results/<run-id>/` (excluded from git):

| File | Content |
| --- | --- |
| `run.json` | Everything recorded in preflight and close, plus the system card: name, version, mode, settings, documentation link, tuning budget used on dev |
| `responses.jsonl` | Per job: card id, `run_job_id`, job type, start time, latency in ms, outcome (`ok`, `timeout`, `error`, `invalid`), the response, usage, trace; for freshness jobs the delay between change and question |
| `scores.jsonl` | Per job: card id, pass, errors (`name`, `severity`, detail), the diagnostics of [06-pass-rules.md](06-pass-rules.md), and the card's track, job, split, tier, licence class, language and difficulty tags |
| `report.json`, `report.md` | 10.8 |

**Sealed runs.** Responses and scores for sealed jobs go to the sealed
directory; `results/` receives track-level numbers only, so the product team
never sees sealed jobs one by one ([07-governance.md](07-governance.md) 7.2).

## 10.8 Report and statistics

- **Headline,** per track and overall: jobs, pass rate, critical-error rate,
  share of jobs without a valid response.
- **Intervals:** 95% percentile intervals from a cluster bootstrap over the
  card's `group` (jobs about the same document are not independent), 10,000
  resamples, seed recorded.
- **Comparisons** of two runs on the same jobs: exact McNemar test on the jobs
  where exactly one system passed; the difference in pass rate with a 95%
  cluster-bootstrap interval; and the claim rung the comparison supports
  ([01-method.md](01-method.md) 1.1; rung 4 needs pre-registration, at least
  10 points and an interval that excludes zero).
- **Slices:** job, language, difficulty tags, tier, licence class. Results on
  non-commercial jobs appear separately and never in a headline.
- **Operations (T8):** load time, latency p50 and p95 per job type, cost per
  100 jobs where reported.
- **Failure view** (dev split only): job card, response and errors side by side.

## 10.9 Adapters

| Adapter | Mode | Purpose |
| --- | --- | --- |
| Oracle | | Returns the gold answer; must pass every job (test) |
| Null | | Returns empty lists and `not_found`; must pass exactly the jobs whose right answer is empty (test) |
| BM25 | Component | Open baseline without a language model; anyone can run it |
| Reference RAG | Component | Open embedding model plus the reference answerer: the "standard RAG" baseline |
| Closed book | Closed book | Memory check |
| Commercial API | Product or component | A knowledge, search or assistant API; the corpus is loaded through the vendor's normal upload or sync |
| MCP | Component | Any system that offers a search tool over the Model Context Protocol |
| Operator | Product | Systems with only a user interface. A person passes each job through a small local form and pastes the answer and its sources; screenshots are kept; a pre-registered sample only; a second operator repeats 10% |

The adapter for a system whose API is not public lives in a private
repository; its settings and results are published with the run.

## 10.10 Packaging

- `python -m pip install 'full-shift[harness]'`, then
  `fullshift run --adapter http://localhost:8080 --built data/built/legal --split dev`,
  `fullshift score results/<run-id>`,
  `fullshift report results/<run-a> results/<run-b>`.
- Adapters ship as container images; one compose file runs the BM25 baseline
  on the dev split end to end.
- Anyone may publish self-run dev and validation results with their
  `responses.jsonl`; the owner can rescore them. Sealed results come only from
  runs by the owner ([TRADEMARKS.md](../TRADEMARKS.md)).

## 10.11 Build order and acceptance tests

1. **Scorer first,** from [06-pass-rules.md](06-pass-rules.md) and the response
   schema. Unit tests with hand-written responses: for every rule and every
   error name, one response that passes and one that fails.
2. **Oracle and null adapters.** The oracle passes 100% of jobs. The null
   adapter passes exactly the jobs whose gold is empty or not answerable
   (L-09, L-06 names that appear nowhere, lists with an empty gold set, L-04
   contracts where enough fields are absent); compute the expected set from the cards.
3. **Gaming adapters,** each of which must fail where stated:

   | Adapter | Must |
   | --- | --- |
   | Returns whole documents as passages | Score no span hits on L-02 |
   | Repeats the best passage K times | Score at most 1 hit in `precision_at_k` |
   | Paraphrases quotes | Get `invented_quote` on every L-08 job |
   | Fills every field with 10 values | Get every non-empty field wrong |
   | Answers every L-09 question | Get `claims_absent_clause` on every L-09 job |
   | Answers L-12 from the old version | Get `old_value_given` or `deleted_document_shown` |

4. **Runner** with in-process adapters, then the HTTP protocol, then BM25 and
   the reference RAG.
5. **Report,** with the bootstrap and McNemar code checked against known cases.
6. **System adapters.**

A harness version is accepted when steps 1 to 3 pass in CI.

## 10.12 Decisions needed

1. The reference answerer's and the judge's language models.
2. Concurrency, timeouts and the freshness delay per comparison (pre-registered).
3. Which commercial systems to include, and when their vendors are told.
4. Whether an outside party repeats one sealed run.
5. Whether to export T1 jobs in BEIR format.
