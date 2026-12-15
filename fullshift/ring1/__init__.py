# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Ring 1: small component retrieval sets, scored the standard way.

A ring 1 set is a corpus, queries and relevance judgements (qrels), as in BEIR
and MTEB. A system ranks documents for each query; the scorer reports nDCG@10,
Recall@50 and MRR@10 per set with bootstrap intervals.

Two profiles (docs/11-ring1.md):

- internal: queries for measuring improvement (dev slices, train splits). All
  sets live in one kept corpus; each run is compared with the previous one.
- public:   the official test queries. Each set runs on its own corpus in an
  emptied system, so numbers are comparable with published ones.
"""

PROFILES = ("internal", "public")
