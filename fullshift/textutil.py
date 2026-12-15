# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Text helpers used by the builders. Pure standard library."""

from __future__ import annotations

import re
import unicodedata

_WORD = re.compile(r"\w+", re.UNICODE)
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """NFC, unify quotes and dashes, drop soft hyphens, collapse whitespace."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("­", "")
    text = (text.replace("’", "'").replace("‘", "'")
                .replace("“", '"').replace("”", '"')
                .replace("–", "-").replace("—", "-"))
    return _SPACE.sub(" ", text).strip()


def slugify(text: str, max_len: int = 80) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text[:max_len].rstrip("-") or "x"


def word_count(text: str) -> int:
    return len(_WORD.findall(text or ""))
