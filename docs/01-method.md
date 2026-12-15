# 1. Method

Full Shift measures whether a company knowledge system can do the jobs people in
a company actually do: find the right passage, fill a form from a file, combine
several documents, answer only with evidence, stay current when files change,
and serve AI agents. It is built for two uses at once:

- **Proof.** Public, comparable results that a client, a reviewer or a competitor
  can check and rerun.
- **Engineering evidence.** Detailed, repeatable measurements a team can develop
  against, without fooling itself.

These two uses pull in opposite directions. Engineers need fast feedback they can
tune against; the public needs proof that nobody tuned against it. The rules
below make one benchmark serve both.

## 1.1 What a result may claim

Every statement about results sits on one rung of this ladder and needs the
evidence listed for that rung.

| Rung | Example | Evidence required | Data used |
| --- | --- | --- | --- |
| 1 Internal signal | "The new ranking helps statute lookups" | Any run, with the item-level differences | Dev split |
| 2 Release gate | "Version 2.4 is no worse than 2.3" | No drop beyond the confidence interval on any track | Validation split |
| 3 Measured strength | "System X finds the right provision in 9 of 10 lookups" | Sealed test, 95% interval stated, enough jobs (1.6) | Sealed test |
| 4 Comparison | "System X finishes more multi-source jobs than system Y" | Pre-registered, paired test, at least 10 points difference with the interval excluding zero, every system at its best documented setup | Sealed test |
| 5 Leadership | "Best of the 6 systems tested on v1.0, on 2 March 2027" | Rung 4 against every system, every track published including losses, outside reviewer signs off | Sealed test |

A leadership claim always names the systems, the version and the date, and
states the margin as a number.

## 1.2 Verified data first

Every job carries a data tier. Headline claims rest only on tiers A to C.

| Tier | What it is | Example | Use |
| --- | --- | --- | --- |
| A Verified gold | Real documents; answers labelled by experts or by an authority | Contract clauses marked by lawyers (CUAD); citations recorded by a legal database (Open Legal Data) | Headline claims |
| B Real documents, our questions | Real documents; questions written by domain reviewers, each checked by a second reviewer | A question a lawyer wrote against a real decision | Headline claims |
| C Real records, our wrapper | Real documents arranged or edited for a job; the gold still follows from the real record | A real contract whose governing-law clause is changed for a freshness job | Headline claims |
| D Generated | Documents written by a language model from a description of the company | Time sheets, internal emails | Only where no real source exists; at most 25% of any track; reported separately |

Why: generated documents are clean and written the way language models write,
which flatters systems built on language models. Real documents carry the
typos, odd structure and legal precision that make real work hard, and their
gold answers cannot be suspected of having been made to fit any system.

## 1.3 The job card

Every benchmark item is a job card: one real task, written so that a
non-expert understands what was asked and why it passed or failed. It names the
person who does the job, what the system receives, the expected output, the
pass rule in plain words, the severity of each kind of error, the gold
evidence, the data tier, the source and its licence. A job without a complete
card does not enter the benchmark. Specification: [02-job-card.md](02-job-card.md).

## 1.4 Tracks and packs

Jobs are organised two ways: by **track** (the capability) and by **pack** (the
fictional company whose files are used).

| Track | Question it answers |
| --- | --- |
| T1 Retrieval | Does the system find the exact passage? |
| T2 Messy documents | Does it still work on real office files, forms and checklists? |
| T3 Multi-source | Can it answer what needs two or more documents or source systems? |
| T4 Grounded answers | Is every statement backed by a verbatim quote, and does it say "not found" when it should? |
| T5 Structured knowledge | Can it answer list and count questions exactly, with evidence? |
| T6 Freshness | Do edits and deletions in the source reach the answers? |
| T7 Agent access | Can an AI agent finish a multi-step task through it? |
| T8 Operations | What do speed and cost look like under realistic load? |

Packs: legal (a 25-lawyer firm, [03-legal-pack.md](03-legal-pack.md)); fiduciary and
industrial machine service follow.

## 1.5 Pass or fail, per job

The headline number is jobs passed out of jobs attempted: the jobs a system
gets done in a shift. Partial credit is kept for diagnosis, never added to the
headline. Each job's pass rule is defined precisely in
[06-pass-rules.md](06-pass-rules.md). Three principles apply everywhere:

- **No receipts, no points.** An answer passes only if it cites a passage that
  states it, word for word.
- **Critical errors are counted separately**: a wrong deadline, amount,
  jurisdiction or party, an invented quote, or a claim that an absent clause
  exists. A job with a critical error never passes, and the critical-error rate
  is published next to the pass rate.
- **"Not found" is scored both ways.** On a question whose answer is not in the
  files, a clear "not found" passes; on an answerable question it is a miss.

## 1.6 How many jobs a claim needs

Jobs needed to detect a difference between two systems run on the same jobs
(paired McNemar test, 5% false-alarm rate). "Disagreement" is the share of jobs
where exactly one of the two systems passes.

| Difference | 20% disagreement, 80% power | 20%, 90% power | 30%, 80% power | 30%, 90% power |
| --- | --- | --- | --- | --- |
| 5 points | 626 | 837 | 940 | 1,257 |
| 10 points | 155 | 206 | 234 | 312 |
| 15 points | 68 | 90 | 103 | 136 |
| 20 points | 37 | 49 | 57 | 75 |

Targets: 300 sealed jobs per track (pooled over packs); about 200 jobs in a pack
and track before claiming anything for that pack; "zero critical errors" only
claimed with volume (0 in 300 jobs bounds the true rate below 1%, in 100 jobs
only below 3%). `fullshift sample-size` computes these numbers.

## 1.7 Developing against the benchmark without fooling ourselves

Jobs are split by a keyed hash of their group, so all jobs about the same
document land in the same split:

- **Dev (40%)**: open. Engineers see every job and every failure. All tuning happens here.
- **Validation (20%)**: only scores and failure counts are looked at. Used to gate releases.
- **Sealed test (40%)**: written outside the repository, held by the benchmark
  owner, run only for pre-registered releases.

The public datasets in this benchmark are public, so their gold answers can be
read by anyone. The sealed split therefore protects against tuning, not
against cheating; that is why each version also adds new, privately written
jobs (tier B) to the sealed test, and why a dev score far above the sealed
score triggers an overfitting review. Details: [07-governance.md](07-governance.md).

## 1.8 Fairness to the systems compared

1. Every system runs in the setup its own documentation recommends for this work, and that page is cited.
2. Every system gets the same tuning budget on the dev split.
3. Every system receives the same original files and reads them its own way.
4. Versions, settings, dates and logs are published with results.
5. Named vendors receive their results 30 days before publication and may propose a better setup.
6. Scoring is rule-based wherever possible; where a language-model judge is needed, it is a model none of the tested systems uses, its prompt is published, and people check 10% of its verdicts.
7. Every result names its mode: product (each system end to end) or component (only the knowledge layer differs, one reference answerer for all). See [10-harness.md](10-harness.md) 10.5.

## 1.9 Threats to validity

| Threat | What it would do | Counter in the design |
| --- | --- | --- |
| Jobs chosen to suit one system | Inflated results | Jobs come from what practitioners do; the catalogue is frozen and published before scored runs |
| Generated documents are easy | Flatters language-model systems | Data tiers; headline claims on real data only |
| Questions copy the gold wording | Overrates keyword and embedding search | Questions phrased the way practitioners ask; every job tagged with its word overlap, results reported per band |
| Public datasets are in model training data | The model answers from memory | Reference run without retrieval; fresh private jobs in the sealed test |
| Tuning to the benchmark | Scores do not transfer | Dev, validation and sealed splits; overfitting alarm |
| Weak baselines | Results that do not convince | Best documented setup, equal budget, right of reply |
| Old data (laws as of a date) | Dated answers | Every dataset states its as-of date |
| Mostly English labelled data | Less evidence for German-speaking clients | German statutes and decisions with authority gold; results per language |
