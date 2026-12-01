# Changelog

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
