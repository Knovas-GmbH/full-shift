# 5. Building the benchmark

## 5.1 Install

```bash
python -m pip install -e '.[hf]'        # Python 3.11 or newer; [hf] only for Hugging Face downloads
```

## 5.2 Download the data

```bash
export HF_TOKEN=...                      # account that accepted the Open Legal Data terms
fullshift fetch legal                    # CUAD, Open Legal Data (full dump), BSARD into data/raw
fullshift fetch legal --old-config dump-20260520-1k   # small Open Legal Data sample instead
fullshift fetch legal --sources cuad     # one source only
fullshift fetch legal --keep-pdfs        # also keep CUAD's original contract PDFs
```

The full Open Legal Data dump is large (several GB of decisions); the builder
streams it and keeps only what the pack needs.

## 5.3 Build

```bash
export FULLSHIFT_SEAL_KEY=...            # the benchmark owner's secret; see 07-governance.md
fullshift build legal                    # writes data/built/legal and sealed/legal
fullshift build legal --include-non-commercial    # adds BSARD jobs, internal use only
```

| Option | Default | Effect |
| --- | --- | --- |
| `--raw` | `data/raw` | Where `fetch` put the data |
| `--out` | `data/built/legal` | Corpus, dev and validation jobs, manifest |
| `--sealed-out` | `sealed/legal` (or `$FULLSHIFT_SEALED_DIR/legal`) | Sealed jobs; keep this outside any shared location |
| `--seed` | 2027 | Every random choice (sampling, grouping) follows this seed |
| `--max-cases` | 5000 | Court decisions in the corpus |
| `--per-category-cap` | 120 | L-08 jobs per clause type (L-09 matches) |
| `--per-job-cap` | 200 | Cap for L-01 forms and L-11 |
| `--field-map F=K` | | Read field F from key K (Open Legal Data) |

Without `FULLSHIFT_SEAL_KEY` the build warns and uses a public key: fine for
development, never for a scored release.

## 5.4 Output

```
data/built/legal/
  corpus.jsonl            every document of the firm, one per line
  jobs/dev.jsonl          dev split job cards
  jobs/validation.jsonl   validation split job cards
  manifest.json           counts, input file hashes, seal-key fingerprint, build notes
sealed/legal/
  jobs.jsonl              sealed split job cards
```

A build is deterministic: the same inputs, seed and seal key give the same
jobs, ids and splits. `manifest.json` records the SHA-256 of every input file,
so a result can always be traced to the exact data it used.

## 5.5 Check

```bash
fullshift validate data/built/legal --sealed sealed/legal
fullshift stats data/built/legal
```

`validate` checks every card (complete, explainable, sourced), that every gold
document is in the corpus, and that every gold span's text equals the document
text at its offsets. Any problem fails the command.

## 5.6 When a source changes its format

Open Legal Data and BSARD field names are read from candidate lists. If a new
dump renames a field, the build stops and names the missing field and the keys
it found:

```bash
fullshift inspect data/raw/openlegaldata/laws.jsonl      # show the first records
fullshift build legal --field-map laws.text=markdown_content
```

Field names: `laws.id`, `laws.book`, `laws.section`, `laws.title`, `laws.text`,
`cases.id`, `cases.file_number`, `cases.court`, `cases.date`, `cases.ecli`,
`cases.text`, `citations.from`, `citations.to`, `citations.to_type`,
`citations.from_type`. Dotted keys (`court.name`) read nested values.

## 5.7 Continuous checks

- `tests` workflow: unit tests on every push (synthetic format fixtures only).
- `data-check` workflow: downloads the real datasets on GitHub, builds the legal
  pack with a throwaway seal key, validates every job and prints counts and
  field names. It uploads nothing. Open Legal Data needs the repository secret
  `HF_TOKEN`; without it that source is skipped.
