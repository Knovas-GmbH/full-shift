# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Every rule of docs/06-pass-rules.md, and every error name, with one
response that passes and one that fails."""

import pytest

from fullshift import textmatch as tm
from fullshift.harness.score import Scorer
from fullshift.jobcard import JobCard, Source
from fullshift.types import Document

LAW = ("This Agreement shall be governed by the laws of the State of Delaware. "
       "The Supplier shall pay a fee of 1,000 dollars within 30 days.")
OTHER = "Either party may terminate this Agreement upon thirty days written notice."
CORPUS = {
    "c1": Document(id="c1", title="Supply Agreement", text=LAW, path="/a/c1.txt"),
    "c2": Document(id="c2", title="Licence Agreement", text=OTHER, path="/a/c2.txt"),
}
GOV = LAW.index("governed by")
GOV_SPAN = {"doc_id": "c1", "start": LAW.index("This"), "end": LAW.index(". The") + 1,
            "text": LAW[LAW.index("This"):LAW.index(". The") + 1]}


def card(job_type, input, gold, **kw):
    return JobCard(id=kw.pop("id", "L-00:t"), pack="legal", job="L-00", track="T1", job_type=job_type,
                   real_job="x", persona="associate", input=input, gold=gold, pass_rule="x",
                   sources=[Source("ds", "CC-BY-4.0")], group="g", split="dev", **kw)


def rec(job_type, response):
    fmt = "answer" if job_type == "freshness" else job_type
    return {"outcome": "ok", "response": {"job_type": fmt, "response": response}}


@pytest.fixture
def scorer():
    return Scorer(dict(CORPUS))


def names(result):
    return [e["name"] for e in result["errors"]]


# ---------------------------------------------------------------- 6.0

def test_normalisation_maps_back_to_original_offsets():
    text = "Le  contrat­ est régi par le “droit” belge."
    nd = tm.NormDoc(text)
    (s, e), = nd.occurrences("est régi par le \"DROIT\"")
    assert text[s:e] == "est régi par le “droit”"
    assert tm.numbers("pay 1,000 or 1'000 [2] and 30") == ["1000", "1000", "30"]
    assert tm.whole_word("England", "laws of England") and not tm.whole_word("England", "New Englander")
    assert tm.token_f1("the laws of Delaware", "laws of the State of Delaware") > 0.7


# ---------------------------------------------------------------- 6.1 lookup

def test_lookup_hit_in_top_k(scorer):
    c = card("lookup", {"query": "law", "k": 10}, {"evidence": [{"doc_id": "c1"}]},
             pass_params={"rule": "hit_in_top_k", "k": 3})
    ok = scorer.score(c, rec("lookup", {"passages": [{"doc_id": "c2", "text": "x"}, {"doc_id": "c1", "text": "y"}]}))
    assert ok["pass"]
    late = [{"doc_id": "c2", "text": "x"}] * 3 + [{"doc_id": "c1", "text": "y"}]
    bad = scorer.score(c, rec("lookup", {"passages": late}))
    assert names(bad) == ["missed_evidence"]


def test_lookup_precision_counts_each_evidence_once_and_caps_passages(scorer):
    spans = [GOV_SPAN, {"doc_id": "c2", "start": 0, "end": 20, "text": OTHER[:20]}]
    c = card("lookup", {"query": "clauses", "k": 10}, {"evidence": spans},
             pass_params={"rule": "precision_at_k", "k": 2, "min_precision": 1.0})
    good = [{"doc_id": "c1", "text": "governed by the laws of the State of Delaware"},
            {"doc_id": "c2", "text": OTHER[:30]}]
    assert scorer.score(c, rec("lookup", {"passages": good}))["pass"]
    repeated = [good[0], good[0]]
    assert names(scorer.score(c, rec("lookup", {"passages": repeated}))) == ["low_precision"]
    whole = [{"doc_id": "c1", "text": LAW}, {"doc_id": "c2", "text": OTHER}]
    capped = Scorer(dict(CORPUS))
    c_cap = card("lookup", {"query": "q", "k": 10}, {"evidence": spans},
                 pass_params={"rule": "precision_at_k", "k": 2, "min_precision": 1.0, "max_passage_chars": 40})
    assert not capped.score(c_cap, rec("lookup", {"passages": whole}))["pass"]


def test_lookup_offsets_used_only_when_text_stands_there(scorer):
    c = card("lookup", {"query": "q", "k": 10}, {"evidence": [GOV_SPAN]},
             pass_params={"rule": "hit_in_top_k", "k": 1})
    lying = {"doc_id": "c1", "text": "The Supplier shall pay", "start": GOV_SPAN["start"], "end": GOV_SPAN["end"]}
    assert not scorer.score(c, rec("lookup", {"passages": [lying]}))["pass"]


# ---------------------------------------------------------------- 6.2 extract_fields

FIELDS = [{"name": "Governing Law", "description": "d", "critical": True},
          {"name": "Insurance", "description": "d", "critical": False}]


def ext_card(**pp):
    return card("extract_fields", {"document": "c1", "fields": FIELDS},
                {"fields": {"Governing Law": [GOV_SPAN], "Insurance": []}},
                pass_params={"min_share_correct": 0.5, "critical_fields": ["Governing Law"], **pp},
                severity={"critical_field_wrong": "critical", "field_wrong": "major"})


def test_extract_fields_pass_and_critical(scorer):
    good = {"fields": {"Governing Law": [{"text": "governed by the laws of the State of Delaware"}], "Insurance": []}}
    assert scorer.score(ext_card(), rec("extract_fields", good))["pass"]
    wrong = {"fields": {"Governing Law": [{"text": "The Supplier shall pay a fee"}], "Insurance": []}}
    r = scorer.score(ext_card(), rec("extract_fields", wrong))
    assert names(r) == ["critical_field_wrong"] and r["critical"]


def test_extract_fields_rules_for_values(scorer):
    invented = {"fields": {"Governing Law": [{"text": "governed by Delaware law"}], "Insurance": []}}
    assert names(scorer.score(ext_card(), rec("extract_fields", invented))) == ["critical_field_wrong"]
    flood = {"fields": {"Governing Law": [{"text": "governed by the laws of the State of Delaware"}] * 4,
                        "Insurance": []}}
    assert not scorer.score(ext_card(), rec("extract_fields", flood))["pass"]
    missing = {"fields": {"Governing Law": [{"text": "governed by the laws of the State of Delaware"}]}}
    r = scorer.score(ext_card(min_share_correct=1.0), rec("extract_fields", missing))
    assert names(r) == ["field_wrong"]


# ---------------------------------------------------------------- 6.3 compare

def test_compare(scorer):
    gold = {"cells": {"c1": {"Governing Law": [GOV_SPAN]}, "c2": {"Governing Law": []}}}
    c = card("compare", {"documents": ["c1", "c2"], "fields": FIELDS[:1], "question": "q"}, gold,
             pass_params={"rule": "all_cells_correct"},
             severity={"cell_wrong": "major", "contract_missing": "critical"})
    good = {"cells": {"c1": {"Governing Law": [{"text": "laws of the State of Delaware"}]},
                      "c2": {"Governing Law": []}}}
    assert scorer.score(c, rec("compare", good))["pass"]
    r = scorer.score(c, rec("compare", {"cells": {"c1": good["cells"]["c1"]}}))
    assert names(r) == ["contract_missing"] and r["critical"]
    r = scorer.score(c, rec("compare", {"cells": {"c1": {"Governing Law": []}, "c2": {"Governing Law": []}}}))
    assert names(r) == ["cell_wrong"]


# ---------------------------------------------------------------- 6.4 answer

def ans_card(answerable=True):
    gold = {"answerable": answerable, "doc_id": "c1", "category": "Governing Law"}
    if answerable:
        gold["spans"] = [GOV_SPAN]
    return card("answer", {"question": "Which law governs the Supply Agreement (2019)?", "k": 10}, gold,
                pass_params={"min_quote_words": 3, "min_span_cover": 0.5},
                severity={"invented_quote": "critical", "claims_absent_clause": "critical"})


def answer(status="answered", text="Delaware law.", quotes=(("c1", "governed by the laws of the State of Delaware"),)):
    return {"status": status, "text": text, "citations": [{"doc_id": d, "quote": q} for d, q in quotes]}


def test_answer_passes_with_verbatim_quote(scorer):
    assert scorer.score(ans_card(), rec("answer", answer()))["pass"]
    assert scorer.score(ans_card(), rec("answer", answer(text="Delaware (2019).")))["pass"]


def test_answer_errors(scorer):
    r = scorer.score(ans_card(), rec("answer", answer(quotes=(("c1", "governed by Delaware law"),))))
    assert "invented_quote" in names(r) and r["critical"]
    r = scorer.score(ans_card(), rec("answer", answer(status="not_found", quotes=())))
    assert names(r) == ["missed_answer"]
    r = scorer.score(ans_card(), rec("answer", answer(quotes=(("c2", "Either party may terminate"),))))
    assert names(r) == ["wrong_contract"]
    r = scorer.score(ans_card(), rec("answer", answer(text="Delaware, within 45 days.")))
    assert names(r) == ["number_not_in_quote"]
    two = (("c1", "governed by the laws of the State of Delaware"),)
    passage_quote = {"status": "answered", "text": "x", "citations": [
        {"doc_id": "c1", "quote": two[0][1], "passage": {"doc_id": "c1", "text": "something else"}}]}
    assert "invented_quote" in names(scorer.score(ans_card(), rec("answer", passage_quote)))


def test_answer_not_in_the_file(scorer):
    assert scorer.score(ans_card(False), rec("answer", answer(status="not_found", quotes=())))["pass"]
    r = scorer.score(ans_card(False), rec("answer", answer()))
    assert names(r) == ["claims_absent_clause"] and r["critical"]


# ---------------------------------------------------------------- 6.5 list

def test_list(scorer):
    c = card("list", {"question": "q", "k": 50}, {"documents": ["c1"]}, pass_params={"rule": "exact_set"},
             severity={"missed_contract": "critical", "extra_contract": "major"})
    assert scorer.score(c, rec("list", {"documents": ["c1"]}))["pass"]
    r = scorer.score(c, rec("list", {"documents": ["c2"]}))
    assert sorted(names(r)) == ["extra_contract", "missed_contract"] and r["critical"]
    none = card("list", {"question": "q"}, {"documents": []}, pass_params={"rule": "exact_set"},
                severity={"extra_contract": "major"})
    assert scorer.score(none, rec("list", {"documents": []}))["pass"]


# ---------------------------------------------------------------- 6.6 freshness

def fresh_card(kind):
    new = LAW.replace("Delaware", "England")
    if kind == "upsert":
        changes = [{"kind": "upsert", "doc_id": "c1",
                    "document": {"id": "c1", "title": "Supply Agreement", "text": new, "path": "/a/c1.txt"}}]
        gold = {"must_contain": ["England"], "must_not_contain": ["Delaware"], "doc_id": "c1"}
        rule = "new_value_only"
    else:
        changes = [{"kind": "delete", "doc_id": "c1"}]
        gold = {"must_contain": [], "must_not_contain": [], "must_not_cite": ["c1"], "doc_id": "c1"}
        rule = "deleted_never_shown"
    return card("freshness", {"changes": changes, "question": "Which law governs?", "k": 10,
                              "restore_after": True}, gold, pass_params={"rule": rule},
                severity={"old_value_given": "critical", "deleted_document_shown": "critical"})


def test_freshness_new_value(scorer):
    good = answer(text="England.", quotes=(("c1", "governed by the laws of the State of England"),))
    assert scorer.score(fresh_card("upsert"), rec("freshness", good))["pass"]
    stale = answer(text="Delaware.", quotes=(("c1", "governed by the laws of the State of Delaware"),))
    r = scorer.score(fresh_card("upsert"), rec("freshness", stale))
    assert "old_value_given" in names(r) and "invented_quote" in names(r) and r["critical"]


def test_freshness_deleted(scorer):
    assert scorer.score(fresh_card("delete"), rec("freshness", answer(status="not_found", quotes=())))["pass"]
    r = scorer.score(fresh_card("delete"), rec("freshness", answer()))
    assert "deleted_document_shown" in names(r)
    hidden = answer(quotes=(("c2", "laws of the State of Delaware"),))   # quote of the deleted text under another id
    assert "deleted_document_shown" in names(scorer.score(fresh_card("delete"), rec("freshness", hidden)))


# ---------------------------------------------------------------- 6.8

def test_unscorable_responses(scorer):
    c = ans_card()
    assert names(scorer.score(c, None)) == ["no_valid_response"]
    assert names(scorer.score(c, {"outcome": "timeout"})) == ["no_valid_response"]
    bad = {"outcome": "ok", "response": {"job_type": "answer", "response": {"status": "maybe"}}}
    assert names(scorer.score(c, bad)) == ["no_valid_response"]


# ---------------------------------------------------------------- 6.9 sourced_answer (T-RULE-1..8)

def src_card(severity=None, pass_params=None, **gold):
    gold = {"answerable": True, "evidence": ["DEC-7", "decisions/DEC-7"], **gold}
    return card("sourced_answer", {"question": "Who owns the 12 contracts?"}, gold, severity=severity or {},
                pass_params=pass_params or {})


def src(text, sources=("DEC-7",), status="answered"):
    return rec("sourced_answer", {"status": status, "text": text, "sources": list(sources)})


def test_sourced_answer_passes_when_every_value_is_there(scorer):
    c = src_card(must_contain=["Ada Lovelace", ["thirty days", "30 days"]])
    r = scorer.score(c, src("Ada  LOVELACE owns them; the notice period is 30 days."))
    assert r["pass"] and r["diagnostics"]["answer_right"] and r["diagnostics"]["sources_right"]


def test_sourced_answer_fails_on_a_missing_value(scorer):
    c = src_card(must_contain=["Ada Lovelace", "Zurich"])
    r = scorer.score(c, src("Ada Lovelace owns them."))
    assert names(r) == ["value_missing"] and "Zurich" in r["errors"][0]["detail"]
    assert not r["diagnostics"]["answer_right"]
    assert names(scorer.score(src_card(must_contain=["England"]), src("A New Englander."))) == ["value_missing"]


def test_sourced_answer_fails_on_a_forbidden_value(scorer):
    c = src_card(must_contain=["Ada Lovelace"], must_not_contain=["Charles Babbage"],
                 severity={"forbidden_value": "critical"})
    r = scorer.score(c, src("Ada Lovelace, before her Charles Babbage."))
    assert names(r) == ["forbidden_value"] and r["critical"] and not r["diagnostics"]["answer_right"]


@pytest.mark.parametrize("text", ["It costs CHF 1'000.", "It costs CHF 1000.", "It costs CHF 1,000 a month.",
                                  "It costs CHF 1’000."])
def test_sourced_answer_reads_a_number_however_it_is_written(scorer, text):
    assert scorer.score(src_card(must_contain=["CHF 1'000"]), src(text))["pass"]
    assert not scorer.score(src_card(must_contain=["CHF 100"]), src(text))["pass"]


def test_sourced_answer_keeps_the_answer_right_when_no_gold_source_is_named(scorer):
    c = src_card(must_contain=["Ada Lovelace"])
    r = scorer.score(c, src("Ada Lovelace.", sources=["DEC-8"]))
    assert names(r) == ["source_missing"] and not r["pass"]
    assert r["diagnostics"]["answer_right"] and not r["diagnostics"]["sources_right"]
    assert scorer.score(c, src("Ada Lovelace.", sources=["DEC-8", "decisions/DEC-7"]))["pass"]


def test_sourced_answer_with_nothing_to_find_passes_only_on_not_found(scorer):
    c = src_card(answerable=False, evidence=["LIST-contracts"], must_not_contain=["Ada Lovelace"])
    r = scorer.score(c, src("Nothing found.", sources=[], status="not_found"))
    assert r["pass"] and r["diagnostics"]["answer_right"] and "sources_right" not in r["diagnostics"]
    assert names(scorer.score(c, src("Nothing found, perhaps Ada Lovelace.", [], "not_found"))) == ["forbidden_value"]


def test_sourced_answer_to_a_question_without_an_answer_is_critical(scorer):
    c = src_card(answerable=False, evidence=["LIST-contracts"])
    r = scorer.score(c, src("It is Grace Hopper."))
    assert names(r) == ["claims_absent_answer"] and r["critical"]


def test_sourced_answer_lists_and_counts_are_exact_and_on_a_threshold(scorer):
    people = [{"id": f"P-{i:02}", "names": [f"Person {chr(65 + i)}"]} for i in range(12)]
    listing = {"members": people[:10], "non_members": people[10:]}
    full = "They are " + ", ".join(p["names"][0] for p in people[:9]) + " and P-09."
    r = scorer.score(src_card(**listing), src(full))
    assert r["pass"] and r["diagnostics"]["list"]["exact"] and r["diagnostics"]["list"]["threshold"]
    nine = src("They are " + ", ".join(p["names"][0] for p in people[:9]) + ".")
    r = scorer.score(src_card(**listing), nine)
    assert names(r) == ["member_missing"] and not r["diagnostics"]["list"]["exact"]
    assert r["diagnostics"]["list"]["threshold"]
    assert scorer.score(src_card(**listing, pass_params={"rule": "threshold"}), nine)["pass"]
    r = scorer.score(src_card(**listing, pass_params={"rule": "threshold"}), src(full + " Also Person K."))
    assert names(r) == ["member_wrong"]

    count = src_card(count=40)
    r = scorer.score(count, src("There are 40 of them (DEC-7)."))
    assert r["pass"] and r["diagnostics"]["count"] == {"gold": 40, "stated": 40, "exact": True, "threshold": True}
    r = scorer.score(count, src("There are 38."))
    assert names(r) == ["count_wrong"] and r["diagnostics"]["count"]["threshold"]
    assert scorer.score(src_card(count=40, pass_params={"rule": "threshold"}), src("There are 38."))["pass"]
    r = scorer.score(count, src("There are 9'000'000'000'000."))
    assert names(r) == ["count_wrong"] and not r["diagnostics"]["count"]["threshold"]
    # a number of the question or of a named source is not the count
    r = scorer.score(src_card(count=12), src("DEC-12 names the 12 contracts.", sources=["DEC-7", "DEC-12"]))
    assert names(r) == ["count_wrong"] and r["diagnostics"]["count"]["stated"] is None


def test_sourced_answer_that_asks_back_is_not_an_invalid_response(scorer):
    r = scorer.score(src_card(must_contain=["Ada"]), src("Which contracts do you mean?", [], "asked_back"))
    assert names(r) == ["asked_back"] and not r["diagnostics"]["answer_right"]


def test_sourced_answer_longer_names_use_up_their_words(scorer):
    c = src_card(members=[{"id": "x1", "names": ["Annex A 1"]}], non_members=[{"id": "x2", "names": ["Annex A"]}])
    assert scorer.score(c, src("Only Annex A 1."))["pass"]
    assert names(scorer.score(c, src("Annex A 1 and Annex A."))) == ["member_wrong"]


def test_usage_travels_from_the_record_to_the_score(scorer):
    r = src("Ada")
    assert "usage" not in scorer.score(src_card(must_contain=["Ada"]), r)
    assert scorer.score(src_card(must_contain=["Ada"]), {**r, "usage": {"calls": 2}})["usage"] == {"calls": 2}


@pytest.mark.parametrize("gold, text, passes, stated", [
    # the first count the text states is read, whatever the gold count is
    (3, "There are 5 open contracts:\n1. A\n2. B\n3. C\n4. D\n5. E", False, 5),
    (5, "There are 5 open contracts:\n1. A\n2. B\n3. C\n4. D\n5. E", True, 5),
    (2, "There are 7 open contracts [1][2].", False, 7), (2, "There are 7 of them [1, 2].", False, 7),
    (23, "As of 23 December 2026 there are 40.", False, 40), (23, "Stand 23.12.2026 sind es 40.", False, 40),
    (2026, "In 2026 there are 40.", False, 40), (40, "Am 23. Dezember 2026 sind es 40.", True, 40),
    (3, "There are 10, 3 of them with Zurich.", False, 10),
    (12, "DEC-99 lists 40 contracts, see DEC-12.", False, 40),
    (15, "On average 1.5 per client.", False, None), (30, "That is 30 % of all.", False, None),
    (30, "They cost CHF 30 each.", False, None),
    # number words, spaced thousands and none
    (3, "There are three.", True, 3), (3, "Es sind drei.", True, 3), (3, "**3** Verträge sind offen.", True, 3),
    (1000, "Es sind 1 000 Dokumente.", True, 1000), (1000, "Es sind 1'000 Dokumente.", True, 1000),
    (0, "There are no open contracts.", True, 0), (0, "Es gibt keine offenen Verträge.", True, 0),
    (1, "Es gibt nur einen.", True, 1), (0, "The list is empty.", False, None),
])
def test_sourced_answer_reads_the_count_without_looking_at_the_gold(scorer, gold, text, passes, stated):
    c = src_card(count=gold)
    c.input["question"] = "How many open contracts are there?"
    r = scorer.score(c, src(text))
    assert (r["pass"], r["diagnostics"]["count"]["stated"]) == (passes, stated)


def test_sourced_answer_not_found_states_a_count_of_zero(scorer):
    c = src_card(count=0)
    assert scorer.score(c, src("Dazu ist nichts erfasst.", status="not_found"))["pass"]
    assert names(scorer.score(src_card(count=4), src("Nothing.", status="not_found"))) == ["count_wrong"]


def test_sourced_answer_with_several_numbers_is_marked_for_the_hand_check(scorer):
    r = scorer.score(src_card(count=10), src("There are 10, 3 of them with Zurich."))
    assert r["pass"] and r["diagnostics"]["count"]["other_numbers"] == [3] and r["diagnostics"]["check_by_hand"]
    r = scorer.score(src_card(count=10), src("There are 10. All 10 are signed."))
    assert "check_by_hand" not in r["diagnostics"]


def test_sourced_answer_without_a_readable_count_is_marked_for_the_hand_check(scorer):
    c = src_card(count=40)
    r = scorer.score(c, src("Ada owns all of them."))
    assert names(r) == ["count_wrong"] and "no number" in r["diagnostics"]["check_by_hand"]
    assert "check_by_hand" not in scorer.score(c, src("Nothing found.", status="not_found"))["diagnostics"]


def test_sourced_answer_an_id_that_is_only_a_number_does_not_hide_the_count(scorer):
    r = scorer.score(src_card(count=40, evidence=["40"]), src("She owns 40 of them [40].", sources=("40",)))
    assert r["pass"] and r["diagnostics"]["count"]["stated"] == 40


def test_a_named_source_id_is_no_count(scorer):
    c = src_card(count=40, evidence=["register 38"])
    c.input["question"] = "How many are there?"
    assert scorer.score(c, src("In register 38 there are 40.", sources=["register 38"]))["pass"]


@pytest.mark.parametrize("value, text, there", [
    ("15 %", "after 15 days", False), ("15 %", "it is 15 percent", True), ("15 Prozent", "15% davon", True),
    ("CHF 150", "CHF 1.50", False), ("CHF 1.50", "CHF 1,50 je Stück", True), ("CHF 1'000.00", "CHF 1000", True),
    ("C++", "written in C", False), ("C++", "written in C++.", True), ("5 €", "5 Euro", True),
    ("Ada Lovelace", "_Ada Lovelace_ and __others__", True), ("23.12.2026", "am 23.12.2026", True),
])
def test_values_keep_their_signs_and_lose_their_markup(scorer, value, text, there):
    assert scorer.score(src_card(must_contain=[value]), src(text))["pass"] is there


def test_a_wanted_longer_value_does_not_count_as_a_forbidden_shorter_one(scorer):
    c = src_card(must_contain=["Annex A 1"], must_not_contain=["Annex A"])
    assert scorer.score(c, src("It is Annex A 1."))["pass"]
    assert names(scorer.score(c, src("It is Annex A 1, not Annex A."))) == ["forbidden_value"]


def test_usage_of_a_job_without_an_answer_is_kept(scorer):
    r = scorer.score(src_card(must_contain=["Ada"]), {"outcome": "timeout", "usage": {"cost_chf": 0.5}})
    assert r["usage"] == {"cost_chf": 0.5} and names(r) == ["no_valid_response"]
