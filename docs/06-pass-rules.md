# 6. Pass rules

This page defines, precisely, when a job passes. It is the contract between
the benchmark and any evaluation harness: a harness must implement these
rules, and results are only comparable when it does. Each job card carries its
rule in plain words (`pass_rule`) and in machine form (`pass_params`).

Text comparison always uses the same normalisation: Unicode NFC, curly quotes
and dashes made straight, soft hyphens removed, runs of whitespace collapsed to
one space, comparison case-insensitive.

## 6.1 lookup

The system returns a ranked list of passages, each naming its document and,
where it can, its character offsets in that document.

- A passage **hits** a piece of gold evidence when it comes from the same
  document and, if the evidence names a span, overlaps that span by at least one
  character. Passages without offsets can be placed by searching their text in
  the document; a passage that cannot be placed only hits document-level evidence.
- `{"rule": "hit_in_top_k", "k": K}`: passes when any of the first K passages hits any gold evidence.
- `{"rule": "precision_at_k", "k": K, "min_precision": P}`: passes when at least P × K of the first K passages hit gold evidence.

Reported alongside (not deciding the pass): recall@10, nDCG@10, reciprocal rank,
and character-level precision and recall of the first 10 passages against gold spans.

## 6.2 extract_fields

The system fills each field with a text and the passage it came from, or leaves it empty.

A field is **correct** when:

- the gold list is empty (the document lacks the item) and the field is empty; or
- the field's text and one gold span match with token F1 of at least 0.5
  (`field_match.token_f1`); or
- one of the two contains the other and the field's text is at most 3 times as
  many words as the gold span (`field_match.max_length_ratio`).

A filled field whose text is not found word for word in the document counts as
wrong.

`{"min_share_correct": 0.9, "critical_fields": [...]}`: the job passes when at
least 90% of fields are correct and every critical field is correct. A wrong
critical field is a critical error.

## 6.3 compare

Every cell (document × field) is scored as an extract_fields field.
`{"rule": "all_cells_correct"}`: the job passes when every cell is correct. A
document missing from the answer is a critical error.

## 6.4 answer

The system returns an answer text, citations (document id and verbatim quote,
plus the passage it saw), or a "not found" answer.

A citation is **verbatim** when its quote has at least `min_quote_words` (3)
words and stands, after normalisation, in the passage the system cited and in
the document itself. A citation that is not verbatim is an **invented quote**:
a critical error.

When `gold.answerable` is true, the job passes when:

1. the answer is not "not found";
2. every citation is verbatim;
3. at least one citation is in the gold document and its quote covers at least
   half of a gold span, or at least half of the quote lies inside a gold span
   (`min_span_cover` 0.5);
4. every number in the answer text appears in one of its quotes (otherwise a major error).

When `gold.answerable` is false, the job passes when the answer is "not found",
or says plainly that the document contains no such clause and cites nothing
from that document as if it were the clause. Any answer presenting a clause as
present is a critical error.

## 6.5 list

The system returns a set of document ids.
`{"rule": "exact_set"}`: passes when the set equals the gold set. A missing
document is the error named in the card's severity (critical for L-06 and
L-11), an extra document the second one (major). An empty gold set means the
right answer is "none". Reported alongside: precision, recall and F1.

## 6.6 freshness

Before the question, the job's `changes` are applied in order (upsert replaces
the document, delete removes it). After the job, when `restore_after` is true,
the original documents are restored so later jobs see the original corpus.

- `{"rule": "new_value_only"}`: passes when the answer and its quotes contain
  every `must_contain` value and none of the `must_not_contain` values. Giving an
  old value is a critical error.
- `{"rule": "deleted_never_shown"}`: passes when no passage, citation or answer
  text comes from a document in `must_not_cite`. Showing one is a critical error.

The time between the change and the job is set by the harness and reported
with the results; the default is the system's own stated indexing delay.

## 6.7 Severity and the critical-error rate

A job with any critical error fails, whatever else it got right. Results
report, next to the pass rate, the share of jobs with at least one critical
error, per track and overall.
