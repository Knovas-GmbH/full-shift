# Changelog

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
