# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""The Brain set: list and count questions over a contract collection (docs/12-brainset.md).

"Which contracts are governed by New York law and contain a change-of-control clause?" A system
must name every such contract and no other. Questions and answers come from the lawyers' labels
of CUAD (job L-04 of the legal pack, open splits only). Any system answers through a JSON Lines
file of contract ids per question, so the scoring does not depend on how it found them.
"""
