# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""The legal pack: a fictional 25-lawyer firm whose files are real legal data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...build import PackBuild, finish, load_catalogue
from . import bsard, cuad, openlegaldata

PACK = "legal"


def build(raw: Path, out: Path, sealed: Path, *, seed: int = 2027, include_non_commercial: bool = False,
          field_map: dict[str, str] | None = None, max_cases: int = 5000,
          per_category_cap: int = 120, per_job_cap: int = 200) -> dict[str, Any]:
    b = PackBuild(pack=PACK, catalogue=load_catalogue(PACK))
    cuad_json = raw / "cuad" / "CUAD_v1.json"
    if cuad_json.exists():
        cuad.build(b, cuad_json, seed, per_category_cap=per_category_cap)
    else:
        b.note(f"CUAD: {cuad_json} missing, contract jobs (L-02, L-04, L-06, L-07, L-08, L-09, L-12) skipped")
    openlegaldata.build(b, raw / "openlegaldata", seed, field_map or {}, max_cases=max_cases,
                        per_job_cap=per_job_cap)
    if include_non_commercial:
        bsard.build(b, raw / "bsard", seed)
    else:
        b.note("BSARD skipped (non-commercial licence); pass --include-non-commercial for internal runs")
    if not b.cards:
        raise SystemExit(f"no jobs built: no dataset found under {raw}. Run `fullshift fetch legal` first.")
    params = {"seed": seed, "include_non_commercial": include_non_commercial, "max_cases": max_cases,
              "per_category_cap": per_category_cap, "per_job_cap": per_job_cap,
              "field_map": field_map or {}}
    return finish(b, out, sealed, params)
