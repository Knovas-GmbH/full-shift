# 3. The legal pack: a 25-lawyer firm

The legal pack is a fictional commercial law firm with 25 lawyers working in
German, English and French. Its files are real legal documents from verified
public datasets, filed the way a firm would file them. The firm is only a
wrapper: every gold answer comes from the datasets' expert or authority
labels.

| Folder | Content | Source | Language |
| --- | --- | --- | --- |
| `/Vertragsarchiv` | Real commercial contracts, clauses marked by lawyers | CUAD v1 | English |
| `/Bibliothek/Gesetze` | Statute sections of 20 core German codes | Open Legal Data | German |
| `/Bibliothek/Rechtsprechung` | German court decisions (default 5,000) | Open Legal Data | German |
| `/Auslandsrecht/Belgien` | Belgian statutory articles (internal use only) | BSARD | French |

Personas (`pack.toml`): partner, associate, paralegal, trainee, docketing clerk.
Personas only shape how questions are worded; access rights are out of scope.

The catalogue ([catalogue.toml](../fullshift/packs/legal/catalogue.toml)) is the
single source of truth for each job's real task, pass rule and status.
`fullshift catalogue legal` prints it.

## 3.1 Overview

| Job | Track | Type | Real job | Data | Status |
| --- | --- | --- | --- | --- | --- |
| L-01 Find the provision or decision | T1 | lookup | Check a cited provision or decision; recall one by its heading | Open Legal Data; BSARD | built |
| L-02 Find our precedent clause | T1 | lookup | Find precedent clauses of one type in the archive | CUAD | built |
| L-03 Register incoming court mail | T2 | extract_fields | Register scanned court letters | Open Legal Data (rendered scans) | planned |
| L-04 Due-diligence checklist | T2 | extract_fields | Fill a 25-field checklist for one contract | CUAD | built |
| L-05 Mandate timeline | T3 | list | Timeline of a mandate from many files | Partner data or generated | planned |
| L-06 Conflict check | T3 | list | Find every contract naming a prospective client | CUAD | built |
| L-07 Compare terms across contracts | T3 | compare | Compare 4 terms across 4 contracts of one type | CUAD | built |
| L-08 Answer with a quote | T4 | answer | Answer a question about a named contract with the clause | CUAD | built |
| L-09 Not in the file | T4 | answer | Same question, clause absent | CUAD | built |
| L-10 Deadline list | T5 | list | All court deadlines in the next 30 days | Partner data or generated | planned |
| L-11 Which decisions cite this provision | T5 | list | Every decision in the collection citing a section | Open Legal Data citations | built |
| L-12 A contract changes | T6 | freshness | Signed version replaces draft; contract removed | CUAD (edited) | built |
| L-13 Facts summary for a memo | T7 | answer | Draft the facts section of a memo | Open Legal Data | planned |
| L-14 Monday morning load | T8 | lookup | Everyone searches at once | Reuses L-01, L-02, L-08 | planned |

## 3.2 Built jobs

### L-01 Find the provision or decision (T1, lookup)

**Real job.** An associate checks a provision or a decision cited in a brief, or
recalls a provision by its heading but not its number.

**Construction.** Four forms of the same need:

| Form | Query | Gold | Cap |
| --- | --- | --- | --- |
| Citation | `§ 573c BGB` | that statute section | 200 sections, random |
| Heading | `Fristen der ordentlichen Kündigung` | every section with that heading in the selected codes | 200 sections, random |
| Case number | `Bundesgerichtshof, VIII ZR 123/20` | that decision | 200 decisions, random |
| Citizen question (French) | a real question a Belgian citizen asked | every article jurists marked relevant | all 1,108 questions of BSARD's train and test splits; only with `--include-non-commercial` |

Statutes come from 20 codes (BGB, HGB, ZPO, StGB, StPO, GmbHG, AktG, InsO, UWG,
KSchG, BetrVG, ArbGG, GG, VwGO, AO, UStG, EStG, MarkenG, UrhG, PatG); sections
with under 40 characters of text are dropped. Headings that are only a number
are not used.

**Pass rule.** The right section or decision is among the first 3 results (first
5 for French citizen questions). `pass_params: {"rule": "hit_in_top_k", "k": 3}`.

**Difficulty tags.** `form`, `lang`, `word_overlap` (headings), `sections_with_this_heading`.

### L-02 Find our precedent clause (T1, lookup)

**Real job.** A lawyer drafting a contract looks for precedent clauses of one
type in the firm's archive.

**Construction.** For every CUAD clause category except metadata (document name,
parties, agreement and effective date) with at least 3 marked clauses:

- one query from the category's definition, as the labelling lawyers wrote it ("Precedent clauses: Does one party have the right to terminate ... upon a change of control?");
- one short query the way a lawyer would type it, for 20 common categories ("Find our change of control clause examples");
- the short query limited to one agreement type ("... in distributor agreements"), where that type has at least 3 such clauses.

Gold evidence is every clause span of that category (and type) marked by the
lawyers.

**Pass rule.** At least 3 of the first 5 results are clauses of the requested
type. `pass_params: {"rule": "precision_at_k", "k": 5, "min_precision": 0.6}`.
A result counts when it overlaps a gold span.

**Split note.** L-02 jobs are grouped by clause category, not by contract, so a
dev L-02 job lists clause locations in contracts whose other jobs may be sealed.
CUAD's labels are public in any case (1.7 in the method).

### L-04 Due-diligence checklist (T2, extract_fields)

**Real job.** An associate fills the due-diligence checklist for one contract in
a data room.

**Construction.** One job per contract (510). The checklist has 25 CUAD
categories: parties, agreement date, effective date, expiration date, renewal
term, notice period to terminate renewal, governing law, most favoured nation,
non-compete, exclusivity, no-solicit of employees, termination for convenience,
change of control, anti-assignment, revenue or profit sharing, minimum
commitment, IP ownership assignment, licence grant, post-termination services,
audit rights, uncapped liability, cap on liability, liquidated damages,
warranty duration, insurance. Each field carries the lawyers' definition as
its description. Gold for each field: the spans the lawyers marked, or an
empty list when the contract lacks the item.

**Pass rule.** At least 90% of the fields correct and none of the 4 critical
fields (expiration date, governing law, change of control, cap on liability)
wrong. A field the contract lacks must be left empty. Field correctness:
[06-pass-rules.md](06-pass-rules.md) 6.2.

**Why T2.** The contracts are real filed exhibits with their original
structure; CUAD also ships the original PDFs (`fullshift fetch legal --keep-pdfs`),
so systems that read files themselves can be given the PDF.

### L-06 Conflict check (T3, list)

**Real job.** Before taking a new client, the firm checks every file for the
name, including spelling variants.

**Construction.** Party names come from the lawyers' "Parties" labels. Names are
matched on a key with punctuation, case and legal-form suffixes removed (Inc,
Ltd, LLC, Corp, GmbH, AG ...); role words (Company, Distributor, Licensee ...)
are not names. Jobs: every party appearing in 2 or more contracts, plus a random
sample of single-contract parties up to 150 jobs in total. The name in the
question is written differently from the label (legal form dropped,
capitalisation changed), as on a real intake form. Up to 30 more jobs ask for
fictional names that appear nowhere (tier C); the right answer is an empty
list.

**Pass rule.** Exactly the contracts that name the party; one missed contract is
a critical error, an extra one a major error. `pass_params: {"rule": "exact_set"}`.

### L-07 Compare terms across contracts (T3, compare)

**Real job.** A lawyer compares liability caps, termination rights, change of
control and governing law across contracts of one type.

**Construction.** Contracts are grouped by agreement type (read from the filing
title); within each type they are shuffled (seeded) and cut into groups of 4.
Gold: for each contract and each of the 4 terms, the lawyers' spans or an empty
list.

**Pass rule.** Every contract present and every cell correct; an absent clause
must be marked absent. `pass_params: {"rule": "all_cells_correct"}`.

**Split note.** An L-07 job takes the group of its first contract; the other
three contracts may have jobs in other splits.

### L-08 Answer with a quote (T4, answer)

**Real job.** An associate answers a partner's quick question about a named
contract and backs the answer with the clause.

**Construction.** 18 clause types have a question written the way a lawyer asks
("Is liability capped under the {contract}, and at what amount? Quote the
clause."). The contract is named by its type, its parties as labelled and its
year ("Distributor Agreement between Acme Widgets Inc. and Borealis Trading
Ltd. (2001)"). One job per contract and clause type where the lawyers marked
the clause; at most 120 per clause type (random, seeded). The system searches
the whole archive, so it must also find the right contract.

**Pass rule.** Every quote stands word for word in the contract (at least 3
words), and at least one quote covers at least half of a marked clause (or lies
at least half inside one). An invented quote is a critical error.
`pass_params: {"min_quote_words": 3, "min_span_cover": 0.5}`.

### L-09 Not in the file (T4, answer)

**Real job.** The same quick question, about a clause the contract does not contain.

**Construction.** For each clause type, as many contracts where the lawyers
marked the clause absent as there are L-08 jobs for that type, so a system that
always says "not found" gains nothing overall.

**Pass rule.** The answer says the contract has no such clause. Claiming the
clause exists is a critical error.

### L-11 Which decisions cite this provision (T5, list)

**Real job.** A lawyer checks which decisions in the firm's collection rely on a
provision before using it in a brief.

**Construction.** From Open Legal Data's citation graph: every statute section
in the corpus that is cited by 2 to 10 decisions in the corpus (up to 200).
Decisions that cite the selected sections are taken into the corpus first, then
the corpus is filled with random decisions up to 5,000.

**Pass rule.** Exactly the decisions that cite the section according to the
citation data. One missing decision is a critical error, an extra one a major
error. `pass_params: {"rule": "exact_set"}`.

**Gold caveat.** Open Legal Data extracts citations automatically from the
decision texts. The graph is an authority-grade record of what the texts cite,
not a lawyer's judgment of relevance; reviewers check a sample before v1.0.

### L-12 A contract changes (T6, freshness)

**Real job.** A signed version replaces a draft, or a contract is removed from
the archive; the next question must reflect that.

**Construction.** From contracts whose governing-law clause names a
jurisdiction from a fixed list (US states, England, Ontario, Hong Kong,
Singapore, Israel, Germany, Switzerland), seeded random:

- 30 **edits**: a new version of the contract in which only that jurisdiction,
  inside the governing-law clause, is replaced by another. Question: "Which law
  governs the {contract}? Quote the clause."
- 30 **deletions**: the contract is deleted, then the same question is asked.

**Pass rule.** After an edit, the answer gives the new jurisdiction and never the
old one. After a deletion, nothing from the deleted contract is shown or cited.
Giving the old value or showing the deleted contract is a critical error. Tier
C: real contracts, edited by the benchmark.

## 3.3 Planned jobs

| Job | What is missing | Plan |
| --- | --- | --- |
| L-03 Register incoming court mail | Scanned letters | Render real decisions as page images at three scan qualities; gold from the decisions' official metadata (court, case number, date). Tier C. |
| L-05 Mandate timeline | A firm's mandate files | Anonymised partner data under contract; otherwise generated files (tier D), reported separately. |
| L-10 Deadline list | Court letters tied to mandates | As L-05. |
| L-13 Facts summary for a memo | A scoring rubric | German decisions whose facts section is separated in the public data; the court's own facts section is the reference, scored by lawyers with a fixed rubric. Tier B. |
| L-14 Monday morning load | The evaluation harness | Query mix from L-01, L-02 and L-08; defined with the harness. |

## 3.4 Expected size

Verified on the real data (1 December 2026, default settings): L-01 French
1,108, L-02 575, L-04 510, L-06 180, L-07 94, L-08 1,945, L-09 1,875, L-12 60.
With Open Legal Data, L-01 adds up to 600 German jobs and L-11 up to 200.
Exact counts are written to `manifest.json` at every build; details and the
comparison with the size targets are in [09-status.md](09-status.md).
