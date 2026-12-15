# 7. Governance

## 7.1 Roles

- **Benchmark owner.** One named person holds the seal key and the sealed jobs,
  runs scored releases and signs off every public number. The owner is not the
  person whose features are measured.
- **Reviewers.** An academic co-author reviews the method; one practitioner per
  pack (a lawyer for the legal pack) reviews the jobs and samples the gold.
- **Maintainers.** Change code and catalogues through pull requests.

## 7.2 Splits and the seal key

Split assignment is an HMAC-SHA256 of a job's `group` under the seal key
(`FULLSHIFT_SEAL_KEY`): 40% dev, 20% validation, 40% sealed. Consequences:

- jobs about the same document always share a split;
- without the key nobody can tell which items are sealed;
- the owner can rebuild the same splits at any time.

Rules:

- The seal key is kept in the owner's password manager and in CI secrets only
  where a scored release runs. Its fingerprint (not the key) is in `manifest.json`.
- Sealed job files never enter this repository, an issue, a chat or a shared
  drive. `.gitignore` excludes `data/`, `sealed/` and `results/`.
- The product team sees sealed results as track scores only, never job by job.
- Because the public datasets' gold is public anyway, each version adds new,
  privately written jobs (tier B) to the sealed test, about 20% per version.

## 7.3 Pre-registration

Before a scored run the owner freezes, in a tagged commit: the catalogue
version, builder version, data input hashes (from `manifest.json`), seed, the
systems and their settings, the comparisons to be reported and the claims
sought (rung 3 to 5 in [01-method.md](01-method.md)). Results report against
exactly that plan; anything else is labelled exploratory.

## 7.4 Versions

| Version | Meaning |
| --- | --- |
| 0.x | Internal; catalogue and builders may change |
| 1.0 | First public release; frozen catalogue, published method |
| major+1 | A pack, track, pass rule or data source changes, so old and new scores are not comparable |
| minor+1 | New jobs added (including the sealed refresh), rules unchanged |

A score is always reported with the benchmark version, the date and the input hashes.

## 7.5 Data licences in use

| Licence class | Allowed |
| --- | --- |
| open | All uses including published results |
| share-alike | All uses; derived data released under the same licence |
| non-commercial | Internal measurement only, unless the authors give written permission |
| restricted | As the dataset's terms allow, recorded in its card |

Published results state the licence classes of the jobs behind them. Results
on non-commercial jobs are never used in marketing.

## 7.6 Licence and names

Code and documentation are under the Apache License 2.0; Knovas GmbH keeps the
copyright, and the [NOTICE](../NOTICE) file must travel with every copy. The
licence grants no rights to the names "Full Shift" and "Knovas"
([TRADEMARKS.md](../TRADEMARKS.md)): only the benchmark owner's runs may be
called verified or sealed-test results. The sealed jobs are never published
and are not covered by the licence. Contributions come in under the same
licence with a Developer Certificate of Origin sign-off
([CONTRIBUTING.md](../CONTRIBUTING.md)).

## 7.7 Release checklist

- [ ] Catalogue frozen and reviewed by the pack's practitioner
- [ ] Gold sample checked by reviewers (at least 50 jobs per pack, disagreements recorded)
- [ ] Fresh private jobs added to the sealed test
- [ ] Build with the real seal key; `fullshift validate` clean; manifest archived
- [ ] Pre-registration commit tagged
- [ ] Systems configured per [01-method.md](01-method.md) 1.8; vendors notified
- [ ] Results reviewed by the outside reviewer before publication
