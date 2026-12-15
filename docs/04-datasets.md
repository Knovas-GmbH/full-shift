# 4. Datasets

Every source is real, labelled by experts or an authority, and downloaded by
`fullshift fetch` from its official home. Nothing downloaded is ever committed
to this repository. Each card below states what the builders rely on, so a
change in a source's format is caught by `fullshift validate` and the
data-check workflow.

## 4.1 CUAD v1: Contract Understanding Atticus Dataset

| | |
| --- | --- |
| What | Real commercial contracts filed with the US SEC, with clauses marked by lawyers in 41 categories |
| Size | 510 contracts, more than 13,000 labels |
| Gold | Expert: lawyers and law students trained by the Atticus Project marked character spans per category; a category the contract lacks is marked absent (tier A) |
| Licence | CC BY 4.0 (`open`) |
| Home | https://www.atticusprojectai.org/cuad · download https://zenodo.org/records/4595826 |
| Fetched as | `CUAD_v1.zip` → `data/raw/cuad/CUAD_v1.json` (SQuAD 2.0 format); `--keep-pdfs` also extracts the original PDFs |
| Builders rely on | `data[].title`, `paragraphs[0].context` (full contract text), `qas[].id` = `<title>__<category>`, `qas[].question` (contains the category definition after "Details:"), `qas[].answers[].text/answer_start`, `qas[].is_impossible` |
| Checks | Every answer span is checked against the contract text; small offset errors are repaired to the nearest exact occurrence and counted in the build notes; spans that cannot be found are dropped and counted |
| As of | Contracts filed up to 2019 (release March 2021) |
| Jobs | L-02, L-04, L-06, L-07, L-08, L-09, L-12 |
| Citation | Hendrycks, Burns, Chen, Ball. CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review. NeurIPS 2021 Datasets and Benchmarks |

## 4.2 Open Legal Data: German laws, decisions and citations

| | |
| --- | --- |
| What | German statutes, court decisions and the citations between them, collected from official sources |
| Size | May 2026 dump: 423,941 decisions, 113,537 laws, 7,438,459 citation edges |
| Gold | Authority: decisions and laws as published by courts and legislators; citations extracted from the decision texts by Open Legal Data (tier A, see the L-11 caveat) |
| Licence | Collection and metadata: Open Database License 1.0 (`share-alike`) |
| Home | https://openlegaldata.io/open-data · Hugging Face `openlegaldata/laws-germany`, `openlegaldata/court-decisions-germany`, `openlegaldata/legal-citation-graph-germany` (config `dump-20260520`; `dump-20260520-1k` is a small sample) |
| Access | Gated on Hugging Face: log in with an account that accepted the terms and set `HF_TOKEN` |
| Fetched as | `data/raw/openlegaldata/laws.jsonl`, `cases.jsonl`, `citations.jsonl` |
| Builders rely on | laws: id, book code, section, title, text; cases: id, file number, court, date, text; citations: from id, to id, and from/to types. Field names are looked up from candidate lists; `--field-map` overrides them (see [05-building.md](05-building.md)) |
| Checks | HTML is stripped; statute sections under 40 characters are dropped |
| Jobs | L-01 (citation, heading, case number), L-11 |
| Share-alike duty | Published data derived from it (for example a released set of L-01 or L-11 jobs) must be released under ODbL |

## 4.3 BSARD: Belgian Statutory Article Retrieval Dataset

| | |
| --- | --- |
| What | Real legal questions from Belgian citizens, matched by experienced jurists to the statutory articles that answer them (French) |
| Size | 1,100+ questions, 22,600+ articles |
| Gold | Expert: jurists linked each question to its relevant articles (tier A) |
| Licence | CC BY-NC-SA 4.0 (`non-commercial`) |
| Home | https://huggingface.co/datasets/maastrichtlawtech/bsard |
| Fetched as | `data/raw/bsard/corpus.jsonl`, `questions.jsonl` (all splits merged; `_split` records the original split) |
| Checks | The questions file on Hugging Face holds about 114,000 rows; only the `train` (886) and `test` (222) splits are the jurist-labelled citizen questions, and only those are used. The build notes count the rows left out |
| Builders rely on | corpus: id, article text, reference; questions: id, question, ids of relevant articles |
| As of | Belgian law as of May 2021, per the dataset authors |
| Jobs | L-01 (French citizen questions), only with `--include-non-commercial` |
| Use | Internal measurement only, unless the authors give written permission for published results |
| Citation | Louis, Spanakis. A Statutory Article Retrieval Dataset in French. ACL 2022 |

## 4.4 Sources planned for later jobs and packs

| Source | For |
| --- | --- |
| Rendered page images of Open Legal Data decisions | L-03 scanned court mail |
| Partner data under contract (anonymised mandate files) | L-05, L-10 |
| Companies House accounts (UK, tagged figures), SEC Financial Statement Data Sets, DocILE, Kleister Charity, TAT-QA | Fiduciary pack |
| NHTSA complaints, service bulletins and recalls; FAA service difficulty reports and airworthiness directives; MaintIE; TechQA | Industry and machine-service pack |
