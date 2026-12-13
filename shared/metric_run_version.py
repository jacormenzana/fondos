# shared/metric_run_version.py
# -*- coding: utf-8 -*-
"""Is a stored fund_metrics row the product of the last evaluation of its fund and family, or a leftover? (FND-0438 audit 1, 2026-12-13)

P2 upserts: a statistic a run stops producing (a fund that became hedged has no currency contribution, a Sharpe whose volatility fell under the floor has no peer percentile) kept its old row, and nothing
downstream could tell it from a current one. P2 now deletes those rows (`metrics_writer.sweep_unproduced`); this module is the second line: the readers that decide something (the P3 scorer, the suspicion
panel, the statistical audit) drop any row that is not current.

The reference is `fund_metric_family_state`: P2 stamps there, per fund and family, the version token the family was last EVALUATED on, also when the evaluation published nothing. A row older than its token is a
leftover. It is deliberately per fund and family and not one global version: a fund P2 no longer recomputes (a frozen NAV) and a family a scoped `--metrics` run left alone stay current on their own version.
A fund, family or metric without a token is not judged (unknown is not stale). One definition for every reader (P#11).
"""
from __future__ import annotations

import re
from typing import Mapping, Optional

import pandas as pd

from shared import config as _cfg
from shared.p2_dq_gate import family_of

_VERSION_RE = re.compile(r"^\d{8}(\.\d{8})?$")        # CALC_VERSION[.family epoch]; anything else ('PRE_V26_UNKNOWN') predates the versions


def load_run_tokens(conn: "psycopg.Connection") -> dict:
    """{(isin, family): version token of its last evaluation}. Empty (nothing is judged) while FAMILY_VERSIONING_ENABLED is OFF: P2 does not keep the table then. Read-only."""
    if not _cfg.FAMILY_VERSIONING_ENABLED:
        return {}
    rows = conn.execute("SELECT isin, family, family_token FROM fund_metric_family_state WHERE metric_version = %s", (_cfg.METRIC_VERSION,)).fetchall()
    return {(r[0], r[1]): r[2] for r in rows}


def is_current(algorithm_version: Optional[str], token: Optional[str]) -> bool:
    """A row is current when its version is the token of its family, or newer (the category percentiles are rewritten for the whole universe also by a run that recomputes a few funds). Pure."""
    if token is None:
        return True
    if not isinstance(algorithm_version, str) or not _VERSION_RE.match(algorithm_version):
        return False
    return algorithm_version >= token


def current_mask(df: pd.DataFrame, tokens: Mapping) -> pd.Series:
    """True for the rows of `df` (columns isin, metric -- a name or a 'metric|horizon|...' key --, algorithm_version) that are current. Pure."""
    if df.empty or not tokens:
        return pd.Series(True, index=df.index, dtype=bool)
    fam = df["metric"].map({m: family_of(m) for m in df["metric"].unique()})
    memo: dict = {}
    out = []
    for isin, f, ver in zip(df["isin"], fam, df["algorithm_version"]):
        key = (ver if isinstance(ver, str) else None, tokens.get((isin, f)))
        if key not in memo:
            memo[key] = is_current(*key)
        out.append(memo[key])
    return pd.Series(out, index=df.index, dtype=bool)
