# Contributing to Full Shift

Thank you for helping. Full Shift is maintained by Knovas GmbH.

## Ground rules

- Never commit data, built jobs, sealed jobs, results, keys or tokens.
  `.gitignore` excludes `data/`, `sealed/` and `results/`; check `git status`
  before every commit.
- Verified data first: new jobs rest on real documents with expert or authority
  labels wherever possible ([docs/01-method.md](docs/01-method.md) 1.2).
- Every job needs a complete, explainable job card
  ([docs/02-job-card.md](docs/02-job-card.md)). How to add jobs, job types and
  packs: [docs/08-extending.md](docs/08-extending.md).
- A change to a pass rule changes what scores mean. Propose it in an issue first.

## Workflow

```bash
python -m pip install -e '.[dev]'
python -m pytest
```

Open a pull request against `main`. The `tests` workflow must pass. Changes to
builders should also pass the `data-check` workflow on the real datasets.

## Licence of contributions

By submitting a contribution you agree that it is licensed under the Apache
License 2.0, as section 5 of the licence states, and you certify the
[Developer Certificate of Origin 1.1](https://developercertificate.org/) by
signing off each commit (`git commit -s`).

Before merging substantial contributions from outside Knovas GmbH, we may ask
you to sign a contributor licence agreement.
