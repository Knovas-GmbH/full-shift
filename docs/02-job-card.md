# 2. The job card

A job card is one benchmark item. Cards are stored as JSON Lines (one card per
line). The JSON Schema is in [jobcard.schema.json](jobcard.schema.json)
(`fullshift schema` prints it); `fullshift validate` checks every card and its
gold evidence against the corpus.

## 2.1 Fields

| Field | Example | Why it is there |
| --- | --- | --- |
| `id` | `L-08:cuad:cuad-acme-...:governing-law` | Unique and stable across builds with the same inputs |
| `pack` | `legal` | Which fictional company |
| `job` | `L-08` | The catalogue entry this card instantiates |
| `track` | `T4` | The capability measured (T1 to T8) |
| `job_type` | `answer` | How the job is executed and scored (2.2) |
| `real_job` | "An associate answers a partner's quick question..." | Makes the result explainable to anyone |
| `persona` | `associate` | Who asks; shapes the wording only |
| `input` | `{"question": "...", "k": 10}` | Exactly what every system receives |
| `gold` | `{"answerable": true, "doc_id": "...", "spans": [...]}` | The expected output and its evidence |
| `pass_rule` | "Every quote stands word for word in the contract..." | The rule in plain words, checkable by a person |
| `pass_params` | `{"min_quote_words": 3, "min_span_cover": 0.5}` | The same rule in machine form ([06-pass-rules.md](06-pass-rules.md)) |
| `severity` | `{"invented_quote": "critical"}` | Which errors are critical, major or minor |
| `tier` | `A` | Data tier ([01-method.md](01-method.md) 1.2) |
| `sources` | `[{"dataset": "CUAD v1", "licence": "CC-BY-4.0", "url": "..."}]` | Where the gold comes from |
| `licence_class` | `open` | Where the job may be used (2.4) |
| `difficulty` | `{"lang": "en", "word_overlap": "low"}` | Lets results be sliced by what makes a job hard |
| `group` | `cuad-doc:cuad-acme-...` | Jobs with the same group always share a split |
| `split` | `dev`, `validation` or `sealed` | Assigned at build time by keyed hash of `group` |
| `version` | `0.1.0` | Builder version that produced the card |
| `authors`, `reviewers` | `["full-shift builder 0.1.0"]` | Who made and who checked the card |

Character offsets (`start`, `end`) always refer to the `text` of the document
in `corpus.jsonl`, and `text` of a span always equals `document.text[start:end]`.
`fullshift validate` enforces this.

## 2.2 Job types: what `input` and `gold` contain

What a system returns for each type is defined in
[response.schema.json](response.schema.json) and scored by
[06-pass-rules.md](06-pass-rules.md). A system only ever receives `input`
([10-harness.md](10-harness.md) 10.4).

**lookup**: find a passage.

```json
"input": {"query": "§ 573c BGB", "k": 10},
"gold":  {"evidence": [{"doc_id": "old-law-123"}]}
```

Evidence may name a span (`start`, `end`, `text`) when the passage within the
document matters (L-02), or only the document (L-01).

**extract_fields**: fill a checklist from one document.

```json
"input": {"document": "cuad-...", "document_title": "Distributor Agreement between ...",
          "fields": [{"name": "Governing Law", "description": "...", "critical": true}, ...]},
"gold":  {"fields": {"Governing Law": [{"text": "...", "start": 1203, "end": 1290}],
                     "Insurance": []}}
```

An empty list means the document lacks the item; the system must leave the
field empty.

**compare**: the same fields for several documents.

```json
"input": {"documents": ["cuad-a", "cuad-b", ...], "document_titles": {...}, "fields": [...], "question": "..."},
"gold":  {"cells": {"cuad-a": {"Cap On Liability": [ ...spans... ], ...}, ...}}
```

**answer**: answer with verbatim quotes, or say "not found".

```json
"input": {"question": "Which law governs the ...? Quote the clause.", "k": 10},
"gold":  {"answerable": true, "doc_id": "cuad-...", "spans": [...], "category": "Governing Law"}
```

For "not in the file" jobs `answerable` is `false` and `spans` is absent.

**list**: return an exact set of documents.

```json
"input": {"question": "Welche Entscheidungen ... zitieren § 573c BGB?", "citation": "§ 573c BGB", "k": 50},
"gold":  {"documents": ["old-case-1", "old-case-7"]}
```

**freshness**: apply changes to the source, then answer.

```json
"input": {"changes": [{"kind": "upsert", "doc_id": "cuad-...", "document": {...new version...}}],
          "question": "Which law governs the ...? Quote the clause.", "k": 10, "restore_after": true},
"gold":  {"must_contain": ["England"], "must_not_contain": ["Delaware"], "doc_id": "cuad-..."}
```

A deletion uses `{"kind": "delete", "doc_id": ...}` and gold `must_not_cite`.
`restore_after` tells whoever runs the job to put the original back afterwards,
so later jobs see the original corpus.

**sourced_answer**: answer in free text and name the sources. For systems that
name sources without quoting them, and for answers that rest on a knowledge
graph instead of a document's wording.

```json
"input": {"question": "Who owns the engine contract, and from when?", "k": 10, "kind": "one_read"},
"gold":  {"answerable": true, "evidence": ["DEC-7", "decisions/DEC-7"],
          "must_contain": ["Ada Lovelace", ["1 March 2027", "1. März 2027"]], "must_not_contain": ["Charles Babbage"]}
```

| Key of `gold` | Meaning |
| --- | --- |
| `answerable` | `false` when the right answer is that there is nothing; the evidence then names the list or node that shows it |
| `evidence` | Ids of the sources that hold the answer. Naming one of them is enough. They need not be in the corpus |
| `must_contain`, `must_not_contain` | Values; a list inside the list holds spellings of one value |
| `members`, `non_members` | A list question: `{"id": ..., "names": [...]}` of every item that belongs, and of items that do not and would be wrong to name |
| `count` | A count question: the number |

An answerable card holds at least one of `must_contain`, `members` and `count`.
A decimal's last zeros and a minus sign are not read: `3.10` equals `3.1` and
`-5 %` equals `5 %`. Do not use a version or a negative number as a value.
`kind` is free: an adapter may use it to choose how it asks the system.
`fullshift validate` refuses any other key, because a misspelt one would weaken
the rule unseen.

## 2.3 Severity

`critical`: the error could cause real harm if acted on (wrong jurisdiction,
missed conflict, invented quote, claiming an absent clause exists, showing a
deleted document). A job with a critical error never passes.
`major`: the job is not done (missing item, wrong cell). `minor`: cosmetic.

## 2.4 Licence classes

| Class | Licences | May be used for |
| --- | --- | --- |
| `open` | CC BY, public domain | Everything, including published results |
| `share-alike` | ODbL, CC BY-SA | Everything; published derived data must carry the same licence |
| `non-commercial` | CC BY-NC(-SA) | Internal measurement only, unless the authors give written permission |
| `restricted` | Registration or research terms | As the terms allow; recorded per dataset |

A card's class is the most restrictive class of its sources. Non-commercial
jobs are only built with `--include-non-commercial`.

## 2.5 Groups and splits

`group` names the source item a job is about (`cuad-doc:<id>`, `old-law:<id>`,
`cuad-category:<name>`). All jobs of one group land in the same split, so a dev
job never reveals the document behind a sealed job about the same contract.
Two exceptions are documented in [03-legal-pack.md](03-legal-pack.md): L-02 jobs (one
clause type across all contracts) and L-07 jobs (several contracts).
