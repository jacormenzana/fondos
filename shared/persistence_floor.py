# shared/persistence_floor.py
# -*- coding: utf-8 -*-
"""
Persistence floor -- the ONE definition of "this fund has enough NAV history to carry alpha_persistence" (P#11, FND-0472).

alpha_persistence is published only for a fund with at least `shared.config.MIN_NAV_PERSIST` monthly NAV rows (84 = 7 years; owner
ruling 2026-11-29, FND-0472 log 3264: 84 months in BOTH engines). Two callers, one rule:

  * live   proyecto2/src/pipeline/run_pipeline.py: the persistence family's `sample_gate`, on the fund's NAV row count;
  * PIT    proyecto3/src/pit_peer_metrics.py: `alpha_persistence` / `trailing_alpha_persistence`, on the number of NAV observations
           of the fund dated <= t, so the verdict at t is what the live rule would have said on t.

Before FND-0472 the PIT engine never read the constant and applied about 54 months by its own window mechanics (36-month windows,
6-month step, 4 windows), so 3_Backtesting reported a rule production does not run.

The value is read from config at CALL time (never bound as a default argument), so a test or a future ruling that changes
MIN_NAV_PERSIST moves both engines at once.
"""
from __future__ import annotations

import numpy as np

from shared import config as _config


def persistence_floor(floor: "int | None" = None) -> int:
    """The minimum number of NAV observations: `floor` when given, else shared.config.MIN_NAV_PERSIST read now."""
    return int(_config.MIN_NAV_PERSIST if floor is None else floor)


def meets_persistence_floor(n_obs, floor: "int | None" = None):
    """True where `n_obs` (an int or an array of observation counts) reaches the persistence floor.

    An int gives a plain bool (the live caller); an array gives a bool array of the same shape (the PIT caller)."""
    ok = np.asarray(n_obs) >= persistence_floor(floor)
    return bool(ok) if ok.ndim == 0 else ok
