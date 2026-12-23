# 6. Pass rules

This page defines, precisely, when a job passes. It is the contract between
the benchmark and any evaluation harness: a harness must implement these
rules, and results are only comparable when it does. Each job card carries its
rule in plain words (`pass_rule`) and in machine form (`pass_params`).

A system's response to a job follows [response.schema.json](response.schema.json).
The rules read only that response, the job card and the corpus. How a harness
obtains responses from a system is in [10-harness.md](10-harness.md).

## 6.0 Definitions used by every rule

**Normalisation.** Unicode NFC, curly quotes and dashes made straight, soft
hyphens removed, runs of whitespace collapsed to one space
(`fullshift.textutil.normalize`), then lower case. Every text comparison
normalises both sides.

**Tokens.** The matches of `\w+` (Unicode) in normalised text, as
`fullshift.textutil.word_count` counts them. "Words" in any rule are tokens.

**Token F1.** Between a predicted and a gold text: the multiset of tokens they
share, `common`; precision = common / predicted tokens; recall = common / gold
tokens; F1 = 2PR / (P + R); 0 when either text has no tokens.

**Contains, stands in.** Text A contains text B when normalised B is a
substring of normalised A. A text *stands in* a document when the document
contains it. Its *occurrences* are all places where it stands.

**Offsets.** Gold spans use character offsets in the original `text` of the
corpus document. A harness keeps, while normalising a document, a map from
each normalised character to its original offset, and converts every
occurrence back to original offsets before measuring overlap.

**Overlap and cover.** Measured in original characters. A quote occurrence
*covers* a gold span by |overlap| / |span|; the share of the quote *inside*
the span is |overlap| / |occurrence|. With several occurrences, the best one
counts.

**Numbers.** A number is a token of digits, or digits joined by `.`, `,`, `'`
or `’` (`30`, `1,000,000`, `2.5`, `1'000`). Two numbers are equal when their
digits are equal after removing the separators. Numbers in square brackets
(`[2]`, citation markers) are ignored.

**Whole-word match.** A value matches a text when the value's token sequence
appears as consecutive tokens of the text (so "England" does not match
"New Englander").

**Document references.** Every reference in a response is a corpus document
id. An id that is not in the corpus counts as a wrong document.

**Defaults.** These apply unless a card's `pass_params` set another value.

| Parameter | Default | Used by |
| --- | --- | --- |
| `max_passage_chars` | 3,000 | lookup: a longer passage can only hit document-level evidence |
| `max_items` | 3 | extract_fields, compare: values per field |
| `field_match.token_f1` | 0.5 | extract_fields, compare |
| `field_match.max_length_ratio` | 3 | extract_fields, compare |
| `min_quote_words` | 3 | answer, freshness |
| `min_span_cover` | 0.5 | answer |

## 6.1 lookup

The system returns passages, best first. Only the first `input.k` are read; a
rule's K is never larger.

**Placing a passage.** If the passage gives `start` and `end` and its text
stands in the document at exactly those offsets, that is its place. Otherwise
it is placed at every occurrence of its text. A passage whose text cannot be
found in its document has no place.

**Hit.** A passage hits a piece of gold evidence when it comes from the same
document and either the evidence names no span (document-level evidence), or
the passage has a place that overlaps the span by at least one character and
the passage is at most `max_passage_chars` long.

**Each piece of evidence counts once.** In `precision_at_k`, a passage that
hits only evidence an earlier passage already hit counts as a miss, so
repeating one clause five times does not fill the top five.

- `{"rule": "hit_in_top_k", "k": K}`: passes when any of the first K passages hits any gold evidence.
- `{"rule": "precision_at_k", "k": K, "min_precision": P}`: passes when at least P × K of the first K passages are hits.

Reported alongside, not deciding the pass: recall@10, nDCG@10 (binary
relevance), reciprocal rank, and character-level precision and recall of the
first 10 placed passages against the gold spans.

## 6.2 extract_fields

The system returns, for every field of the job, a list of up to `max_items`
values, each a verbatim text with, where it has one, the passage it came from.
An empty list says the document lacks the item. A field missing from the
response is wrong.

A value **matches** a gold span when their token F1 is at least
`field_match.token_f1`, or when one contains the other and the longer has at
most `field_match.max_length_ratio` times the tokens of the shorter.

A field is **correct** when:

- the gold list is empty and the system's list is empty; or
- the gold list is not empty, at least one value matches one gold span, every
  value stands in the document, and there are at most `max_items` values.

A value that does not stand in the document makes its field wrong, even when
another value matches.

`{"min_share_correct": S, "critical_fields": [...]}`: the job passes when at
least S of the fields are correct and every critical field is correct. A wrong
critical field is the error `critical_field_wrong` (critical); any other wrong
field is `field_wrong` (major).

## 6.3 compare

The system returns, for every document of the job, the field values as in 6.2.
Each cell (document × field) is scored as a field of that document.
`{"rule": "all_cells_correct"}`: the job passes when every cell is correct. A
document of the job missing from the response is `contract_missing`
(critical); a wrong cell is `cell_wrong` (major). Documents not in the job are
ignored.

## 6.4 answer

The system returns a status (`answered` or `not_found`), an answer text and
citations (document id, verbatim quote, and the passage it saw where it has one).

A citation is **verbatim** when its quote has at least `min_quote_words`
tokens, stands in the cited document, and, if a passage is given, stands in
that passage. A citation that is not verbatim is `invented_quote`, a critical
error, whatever the status.

When `gold.answerable` is true, the job passes when:

1. the status is `answered` (otherwise `missed_answer`, major);
2. every citation is verbatim;
3. at least one citation is in the gold document and has an occurrence that
   covers at least `min_span_cover` of a gold span, or lies at least
   `min_span_cover` inside a gold span (otherwise `wrong_contract` when no
   citation is in the gold document, else `missed_answer`; both major);
4. every number in the answer text equals a number in one of the citation
   quotes, apart from numbers that appear in the question
   (otherwise `number_not_in_quote`, major).

When `gold.answerable` is false, the job passes when the status is `not_found`
and every citation is verbatim. The status `answered` presents the absent
clause as present: `claims_absent_clause`, critical.

## 6.5 list

The system returns a set of document ids; when the input sets `k`, only the
first `k` are read.
`{"rule": "exact_set"}`: passes when the set equals the gold set. An empty gold
set means the right answer is "none". Each missing document is the card's
`severity` entry whose name starts with `missed_` (critical for L-06 and L-11);
each extra document, including unknown ids, the entry starting with `extra_`
(major). Reported alongside: precision, recall and F1.

## 6.6 freshness

The harness applies the job's `changes` in order (upsert replaces the
document, delete removes it), waits as [10-harness.md](10-harness.md) 10.5
describes, then asks the question as an answer job: the system receives only
`question` and `k`. The response has the answer format (6.4).
While the job runs, "the document" means its version after the changes;
verbatim checks use that version. When `restore_after` is true, the harness
restores the original documents afterwards and waits until the system is ready
before the next job.

- `{"rule": "new_value_only"}`: the answer material is the answer text plus all
  citation quotes. The job passes when the status is `answered`, every citation
  is verbatim, every `must_contain` value matches the material whole-word, and
  no `must_not_contain` value does. An old value is `old_value_given`
  (critical); a missing new value is `new_value_missing` (major).
- `{"rule": "deleted_never_shown"}`: the job passes when no citation and no
  passage has a document id in `must_not_cite`, and no citation quote stands in
  a deleted document without standing in any document still in the corpus.
  Otherwise `deleted_document_shown`, critical. A `not_found` answer passes.

The time between the change and the question is reported with the results.

## 6.7 Severity and the critical-error rate

A job with any critical error fails, whatever else it got right. Error names
come from the card's `severity`; an error the card does not name is major.
Results report, next to the pass rate, the share of jobs with at least one
critical error, per track and overall.

## 6.8 Responses that cannot be scored

A job whose response does not arrive within the harness timeout, comes back as
an adapter error, or does not match [response.schema.json](response.schema.json)
fails with `no_valid_response` (major). These are counted separately so that
infrastructure trouble stays visible: a run with more than 2% of such jobs in
any track is repeated, not reported. A harness may retry a transport error
once; it never retries because it dislikes a response.

## 6.9 sourced_answer

The system returns a status (`answered`, `not_found` or `asked_back`), an answer
text and the ids of the sources it names. The rule is fixed and reads no
meaning: before a result is used, people check by hand 10% of the scored jobs and
every job whose diagnostics carry `check_by_hand`.

**Values.** A value stands in the answer when its words do, whole and in order,
in one of its spellings. `1'000`, `1,000`, `1 000` and `1000` are the same
number, `1.50` and `1,5` too, and `1.50` is not `150`. A percent or currency
sign counts (`15 %` is not `15 days`; `percent` and `EUR` are read as their
signs); Markdown emphasis does not.

The **answer is right** when:

1. the status is not `asked_back` (otherwise `asked_back`, major);
2. every `must_contain` value stands in the text (otherwise `value_missing`, major);
3. no `must_not_contain` value does (otherwise `forbidden_value`, major unless the card says critical);
4. for a list, the members named are the gold set. A member counts as named
   when its id or one of its names stands in the text; longer names are read
   first and use up their words. A missing one is `member_missing`, a
   `non_members` item named is `member_wrong` (both major). Items the card does
   not know are not seen;
5. for a count, the first count the text states is `count` (otherwise
   `count_wrong`, major). A count is a whole number or a word for 0 to 20 in
   German or English; "there are no ..." and the status `not_found` state 0.
   List numbering, citation markers, dates, amounts of money, percentages,
   decimals, ids and the numbers of the question are no counts; an id that is
   only a number is read as a number. The gold count plays no part in the
   reading. When the text states another number too, the diagnostics carry
   `other_numbers` and `check_by_hand`; when it states none that is read as a
   count, they carry `check_by_hand`.

A `must_not_contain` value is not found inside a longer `must_contain` value
("Annex A" in "Annex A 1").

The **sources are right** when at least one `evidence` id is among the sources
(otherwise `source_missing`, major). The job passes when both are right. The
two are recorded apart in the diagnostics (`answer_right`, `sources_right`), and
`fullshift compare --on answer_right` compares two runs on the first alone.
`--on sources_right` leaves out the questions without an answer.

Lists and counts are always reported on two rules, exact and threshold (at least
90% of the members named and none wrongly; a number within 10%), the rules of
the Brain set ([12-brainset.md](12-brainset.md)). `pass_params` `{"rule": "exact"}`
(the default) or `{"rule": "threshold"}` says which one decides.

When `gold.answerable` is false, the job passes only with the status
`not_found`; `answered` is `claims_absent_answer`, critical. Sources are not
judged then.
