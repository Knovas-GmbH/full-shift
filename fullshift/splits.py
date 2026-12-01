# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Assigning jobs to dev, validation and sealed splits.

Split assignment is a keyed hash of the job's group, so:

* jobs about the same source document always share a split (no leakage of a
  sealed contract through a dev job about the same contract);
* with a secret key (env FULLSHIFT_SEAL_KEY) nobody without the key can tell
  which public-dataset items are in the sealed test, even though the datasets
  themselves are public;
* the assignment is reproducible for whoever holds the key.

See docs/09-governance.md.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import warnings

DEFAULT_SHARES = {"dev": 0.40, "validation": 0.20, "sealed": 0.40}
PUBLIC_KEY = b"full-shift-public-not-secret"


def seal_key() -> bytes:
    key = os.environ.get("FULLSHIFT_SEAL_KEY", "")
    if not key:
        warnings.warn(
            "FULLSHIFT_SEAL_KEY is not set: splits use a public key, so the sealed "
            "split is NOT secret. Fine for development, never for a scored release.",
            stacklevel=2,
        )
        return PUBLIC_KEY
    return key.encode("utf-8")


def assign(group: str, key: bytes, shares: dict[str, float] = DEFAULT_SHARES) -> str:
    digest = hmac.new(key, group.encode("utf-8"), hashlib.sha256).digest()
    u = int.from_bytes(digest[:8], "big") / 2**64
    cumulative = 0.0
    for name, share in shares.items():
        cumulative += share
        if u < cumulative:
            return name
    return list(shares)[-1]
