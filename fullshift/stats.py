# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Sample-size arithmetic used to size the benchmark. See docs/01-method.md, section 6."""

from __future__ import annotations

from math import ceil, sqrt
from statistics import NormalDist


def jobs_for_paired_difference(diff: float, discordance: float, alpha: float = 0.05,
                               power: float = 0.8) -> int:
    """Jobs needed to detect a pass-rate difference `diff` between two systems run
    on the same jobs (McNemar test, two-sided).

    discordance: expected share of jobs where exactly one of the two systems passes.
    """
    if not 0 < diff < 1 or not 0 < discordance <= 1:
        raise ValueError("diff and discordance must be shares between 0 and 1")
    if diff * diff >= discordance:
        raise ValueError("discordance must exceed diff squared")
    z = NormalDist().inv_cdf
    za, zb = z(1 - alpha / 2), z(power)
    n = (za * sqrt(discordance) + zb * sqrt(discordance - diff * diff)) ** 2 / diff ** 2
    return ceil(n)


def interval_half_width(pass_rate: float, n: int, z: float = 1.96) -> float:
    """Half-width of the normal-approximation 95% interval for a pass rate."""
    return z * sqrt(pass_rate * (1 - pass_rate) / n)


def zero_error_upper_bound(n: int) -> float:
    """95% upper bound on the true error rate after 0 errors in n jobs (rule of three)."""
    return 3 / n
