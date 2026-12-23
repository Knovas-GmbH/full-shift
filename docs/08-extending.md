# 8. Extending the benchmark

## 8.1 A new job in an existing pack

1. Interview two people who do the work. Five prompts find the jobs: which forms
   do you fill every week (T2); what do you look up most (T1); when do you open
   several systems for one answer (T3); which lists or deadlines do you keep
   (T5); what goes wrong when a document changes (T6).
2. Add an entry to the pack's `catalogue.toml`: `id`, `title`, `track`,
   `job_type`, `persona`, `real_job`, `pass_rule`, `status`, `sources`, `tier`,
   and `plan` while it is planned. The `real_job` must make sense to someone
   outside the field.
3. Find a verified source (tiers A to C, [01-method.md](01-method.md) 1.2). Add a card to
   [04-datasets.md](04-datasets.md) and the source to `SOURCES` in `fullshift/build.py`.
4. Write the builder function. It reads the source, adds documents with
   `PackBuild.add_doc`, and creates cards with `PackBuild.card`, which copies
   `real_job` and `pass_rule` from the catalogue. Set:
   - `group` to the source item the job is about, so related jobs share a split;
   - `pass_params` in the machine form of [06-pass-rules.md](06-pass-rules.md);
   - `severity` for every error that matters, critical where acting on it could cause harm;
   - `difficulty` tags that explain what makes the job hard.
5. Use seeded randomness only (`random.Random(seed + n)`), so builds are reproducible.
6. Extend the fixtures in `tests/conftest.py` with a few synthetic records in the
   source's exact format and assert the new job is built and valid.
7. Set the catalogue status to `built`; `test_every_built_job_is_marked_built_in_catalogue` enforces the match.
8. Document the job in the pack's page (real job, construction, gold, pass rule, caveats).

## 8.2 A new job type

Add it to `JOB_TYPES` and `_validate_shape` in `fullshift/jobcard.py`, describe
its `input` and `gold` in [02-job-card.md](02-job-card.md), define its pass rule in
[06-pass-rules.md](06-pass-rules.md), and add a check in `fullshift/validate.py`.
The harness needs its response format (`harness/responses.py`,
`docs/response.schema.json`), its scorer (`harness/score.py`), its branch in the
reference answerer (`harness/answerer.py`) and its oracle and null answers
(`harness/baselines.py`). Write `docs/jobcard.schema.json` again with
`fullshift schema`.

## 8.3 A new pack

Create `fullshift/packs/<pack>/` with `pack.toml` (the fictional company, its
folders and personas), `catalogue.toml`, one module per source and a `build()`
function like the legal pack's; register it in `fullshift/packs/__init__.py`
and in the CLI; add a page `docs/<nn>-<pack>-pack.md`.
