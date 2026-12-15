# 12. The Brain set: list and count questions

Search benchmarks ask for the best documents. A lawyer often needs something
else: **every** contract with a change-of-control clause under New York law,
and none that lacks one. The Brain set measures that. A system must name the
complete list, and how many there are.

## 12.1 Questions

Built from the lawyers' labels of CUAD (job L-04 of the legal pack), open
splits only (`dev`, `validation`; the sealed split is refused):

- one question per clause kind whose list has 1 to 25 contracts
  ("Which contracts contain a change-of-control clause?");
- one per (governing law, clause kind) pair whose list has 1 to 25 contracts
  ("Which contracts are governed by the law of Delaware and contain an
  anti-assignment clause?");
- one pair per clause kind whose list is empty (the "none in the files" case).

16 CUAD clause kinds and 40 jurisdictions are used
(`fullshift/brainset/questions.py`). Governing law is read from CUAD's
"Governing Law" spans; a clause naming none of the 40 is `other`, and
questions about `other` are left out because they have no plain wording.
Questions come in a fixed random order (seed 20261215), so the first N are a
fair sample when a budget allows only part of them.

`fullshift brainset questions` writes `questions.jsonl`: the contracts in
scope on the first line, then one question per line with its id, text, the
labels it was built from (`where`) and the labelled list (`gold`).

## 12.2 Answers and scores

A system answers with `answers.jsonl`, one line per question it answered:
`{"id": "bs:anti_assignment:delaware", "contracts": [...], "input_tokens": 0}`.
How it found them is up to the system: a database query, search, a language
model, or a person. `input_tokens` is the language-model input the answer cost
at question time (0 if none); it is reported, not scored.

| Measure | Rule |
| --- | --- |
| List exact | the listed set equals the labelled set |
| List threshold | at least 90 % of the labelled contracts listed, none wrongly |
| Count exact | the number equals the labelled number |
| Count threshold | the number within 10 % of the labelled number |
| Recall, precision | per contract, summed over the questions |

Contracts outside the scope are ignored. Only answered questions are scored;
`compare` scores every system on the questions all of them answered.

"List exact" is strict: one missed contract fails the question. Per-contract
recall and precision show how close a system came.

## 12.3 Baseline: Azure AI Search with a language model

Search plus a model at question time is how most company knowledge systems
answer such a question. `fullshift/brainset/azure.py` sets it up the way
Azure documents it for a customer: one Azure AI Search index of every corpus
contract in passages of about 2,000 characters, semantic ranker on, extractive
captions. Per question the model may search 5 times (top 30 passages), then
answers with contract ids. `ask` takes any tools, so another system can be
measured with the same model, budget and prompt shape.

```bash
fullshift brainset questions --built data/built/legal --out results/brainset
export AZURE_SEARCH_API_KEY=...            # admin key of a Basic service with the semantic ranker
fullshift brainset azure-load --built data/built/legal --azure-config azure.toml
export ANTHROPIC_API_KEY=...
fullshift brainset azure-run --azure-config azure.toml --model anthropic:<model> \
    --out results/brainset --max-input-tokens 8000000
fullshift brainset score --out results/brainset --answers my-system.jsonl --name "My system"
fullshift brainset compare --out results/brainset     # compare.md
```

`azure.toml` holds `endpoint` and `api_key_env` (the key itself never goes in
the file), optionally `brainset_index`. A full run of the 398 questions of the
legal pack costs about 60,000 model input tokens per question; with
`--max-input-tokens` it stops asking new questions past the budget, and the
fixed order keeps the answered part a fair sample. Delete the search service
after the run: it is billed by the hour.
