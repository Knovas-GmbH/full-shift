# 9. Status

## 9.1 Verified build on the real data

The `data-check` workflow downloaded the real datasets on GitHub, built the
legal pack with a throwaway seal key and validated every job: every gold
document present in the corpus, every gold span equal to the document text at
its offsets.

Build of 1 December 2026, builder 0.1.0 (jobs unchanged in 0.2.0), with `--include-non-commercial`:

| | |
| --- | --- |
| Documents | 23,143: 510 CUAD contracts (English), 22,633 BSARD articles (French) |
| CUAD spans | 13,823 lawyer-marked spans read; 0 offsets needed repair; 0 dropped |
| BSARD questions | 1,108 real citizen questions used; 113,165 rows of the `synthetic` split left out |
| Jobs | 6,347, 0 validation problems |
| Splits | dev 2,488 · validation 1,289 · sealed 2,570 |
| Tiers | A 6,257 · C 90 |
| Licence classes | open 5,239 · non-commercial 1,108 |

| Job | Jobs | Track |
| --- | --- | --- |
| L-01 (French citizen questions, non-commercial) | 1,108 | T1 |
| L-02 Find our precedent clause | 575 | T1 |
| L-04 Due-diligence checklist | 510 | T2 |
| L-06 Conflict check | 180 | T3 |
| L-07 Compare terms across contracts | 94 | T3 |
| L-08 Answer with a quote | 1,945 | T4 |
| L-09 Not in the file | 1,875 | T4 |
| L-12 A contract changes | 60 | T6 |

Without non-commercial data (the default), the pack has 5,239 jobs.

## 9.2 The harness on the real data

The same workflow ran the harness on the real build (dev and validation splits,
1 December 2026, harness 0.3.0):

| System | Jobs | Passed | Expected |
| --- | ---: | ---: | --- |
| Oracle (returns the gold answer) | 3,940 | 3,940 | all: the scorer accepts every gold answer |
| Whole documents as passages (L-02) | 317 | 0 | none |
| Best passage repeated (L-02) | 317 | 0 | none |
| Paraphrased quotes (L-08) | 1,238 | 0 | none |
| 10 values per field (L-04, L-07) | 376 | 0 | none |
| Answers every L-09 question | 1,193 | 0 | none |
| Ignores changes (L-12) | 42 | 0 | none |
| Null (dev) | 2,742 | 873 | exactly the jobs whose right answer is empty |
| BM25, no language model (dev) | 2,742 | 216 (7.9%) | a floor, not a competitor |

Every job of every run had a valid response. BM25 passes 31.7% of L-01 and
64.1% of L-06 but almost no answer or checklist jobs: without a language model
it answers every L-09 question, so its critical-error rate is 39%.

## 9.3 Not yet verified on real data

**Open Legal Data (L-01 German, L-11).** The dataset is gated on Hugging Face,
and the repository has no `HF_TOKEN` secret yet, so the data check skipped it.
The builder is tested on synthetic fixtures in the formats described by Open
Legal Data (`markdown_content`, `court.name`, slug-keyed citation graph), but
the exact field names for the law book, the section number and the citation
columns have not been seen on the real files. To verify: add a repository
secret `HF_TOKEN` from an account that accepted the dataset's terms, then run
the `data-check` workflow. If a field name differs, the build stops and names
it; fix with `--field-map` or by adding the name to `FIELDS` in
`fullshift/packs/legal/openlegaldata.py`.

## 9.4 Size against the targets

Target: 300 sealed jobs per track ([01-method.md](01-method.md) 1.6). Sealed is
about 40% of each job type.

| Track | Jobs now (open + non-commercial) | About sealed | Against target |
| --- | --- | --- | --- |
| T1 Retrieval | 1,683 | 670 | met; German jobs (up to 600) to come with Open Legal Data |
| T2 Messy documents | 510 | 200 | short; L-03 scanned court mail planned |
| T3 Multi-source | 274 | 110 | short; L-05 planned; more L-07 groups possible |
| T4 Grounded answers | 3,820 | 1,530 | met |
| T5 Structured knowledge | 0 | 0 | L-11 waits for Open Legal Data (up to 200); L-10 planned |
| T6 Freshness | 60 | 24 | short; raise `freshness_jobs` (up to all contracts with a governing-law clause) |
| T7 Agent access | 0 | 0 | L-13 planned |
| T8 Operations | 0 | 0 | L-14, with the harness |

## 9.5 Open points

1. **Practitioner review.** A lawyer should review the catalogue wording and a
   sample of at least 50 jobs per job type before v1.0, recording any
   disagreement with the gold.
2. **Public gold.** CUAD's and BSARD's labels are public; the sealed split
   protects against tuning, not against reading. Fresh privately written jobs
   (tier B) should join the sealed test before any public claim.
3. **Contract names.** Contracts are named by agreement type (read from the
   filing title), the lawyer-labelled parties and the filing year. Names are
   unique in the corpus; a reviewer should check that they read naturally.
4. **L-04 parties field.** CUAD lists each party as a separate span; the
   current field rule accepts a match with any one of them. A stricter rule
   (all parties) can be set in the harness.
5. **L-02 query wording.** The "description" form uses the labelling lawyers'
   definitions word for word, so its word overlap with the clauses is high; the
   "short" forms are the realistic ones. Results should be reported per form.
6. **Licences.** BSARD is non-commercial: internal use only unless the authors
   agree. Jobs derived from Open Legal Data are share-alike (ODbL). This
   repository's code and documentation are under the Apache License 2.0; the
   names are covered by [TRADEMARKS.md](../TRADEMARKS.md). Registering "Full
   Shift" as a trademark needs a clearance search first.
7. **Evaluation harness.** Built in 0.3.0 ([10-harness.md](10-harness.md)):
   runner, scorer, reports, comparisons, oracle, null, BM25 and gaming adapters,
   component mode. Unit tests cover every pass rule and error name; the
   `data-check` workflow checks the oracle, the gaming adapters and BM25 on the
   real datasets. Not built: closed-book mode, MCP and operator adapters, T7 and
   T8 jobs. Decisions still open: 10.12.
