# proyecto3/src/macro_legs.py
# -*- coding: utf-8 -*-
"""
Layer-3 macro multipliers calibrated WITHIN each Fund_Nature -- FND-0479 (owner ruling 2026-12-05, spec doc/decisiones/PREREG_FND-0479.md).

Why: the macro multipliers retired on 2026-10-04 compared the stored betas with static thresholds written for another scale (the betas are fitted
on monthly log returns against factors in percent units: the thresholds were 7-118x off), so they never fired. Here each cut-off is a
cross-sectional quantile of ONE scoring date's frame, computed per Fund_Nature on one row per fund family: unit-invariant by construction,
no comparison of a short-term bond fund with an equity fund, and point-in-time by construction (the function only sees the frame it is given;
the caller passes the frame of one date).

Pure module (R-7): pandas / numpy / shared.config only; no DB, no pipeline import. Not the data-freshness "macro legs" of data_freshness.py.

    leg_cutoffs(frame, ...)          -> {leg: {nature: cut | None}}   (None = fewer than min_families families with a signal: the leg is neutral there)
    macro_leg_multipliers(frame, ...) -> DataFrame indexed like frame: macro_mult (capped product) + one column per leg (its factor, 1.0 if not applied)

frame: one row per fund (index isin) with Fund_Nature, fund_family_id (missing = the fund is its own family) and the signal columns
(beta_spread_hy, beta_vix, vol_ann, beta_oil, beta_rate_eu). Missing columns or NaN give a neutral leg, never an error.
"""

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import config as _config

NATURE_COL = "Fund_Nature"
FAMILY_COL = "fund_family_id"
VIX_RESID = "beta_vix_resid"
FAMILIES = ("crisis", "inflation")


def legs_config(legs: "dict | None" = None) -> dict:
    """The leg table (shared.config.MACRO_LEGS unless one is injected), validated: a bad row raises (never a silent neutral leg)."""
    legs = _config.MACRO_LEGS if legs is None else legs
    for name, spec in legs.items():
        if spec["family"] not in FAMILIES:
            raise ValueError(f"leg {name}: family must be one of {FAMILIES}, got {spec['family']!r}")
        if spec["tail"] not in ("low", "high"):
            raise ValueError(f"leg {name}: tail must be 'low' or 'high', got {spec['tail']!r}")
        if not 0.0 < float(spec["q"]) < 1.0 or not float(spec["mult"]) > 0.0:
            raise ValueError(f"leg {name}: q must be in (0, 1) and mult > 0")
    return legs


def _family_key(frame: pd.DataFrame) -> pd.Series:
    """The fund family of every row; a fund with no family id is its own family (keyed by its isin)."""
    idx = frame.index.astype(str)
    if FAMILY_COL not in frame.columns:
        return pd.Series(idx, index=frame.index)
    fam = frame[FAMILY_COL]
    missing = fam.isna() | (fam.astype(str).str.strip() == "")
    return pd.Series(np.where(missing, "isin:" + idx, "fam:" + fam.astype(str)), index=frame.index)


def _family_medians(frame: pd.DataFrame, cols: list) -> pd.DataFrame:
    """One row per fund family (median of its classes) over `cols`, rows with any NaN in `cols` dropped first."""
    d = frame[cols].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()     # non-finite = missing
    if d.empty:
        return d
    return d.groupby(_family_key(frame).loc[d.index]).median()


def linear_fit(x, y) -> "tuple[float, float] | None":
    """Least-squares line y = a + b * x; None when a value is not finite, x is constant (a float variance of a constant is not exactly 0) or the
    fit is not finite. The one residualisation of the macro legs AND of the PIT crisis variants (pit_crisis_variants.signal, P#11)."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if len(x) < 2 or len(x) != len(y) or not (np.isfinite(x).all() and np.isfinite(y).all()):
        return None
    if np.ptp(x) <= 1e-12 * max(float(np.abs(x).max()), 1e-300):
        return None
    var = float(np.var(x))
    if not math.isfinite(var) or var <= 0.0:
        return None
    b = float(np.cov(x, y, bias=True)[0, 1] / var)
    a = float(y.mean() - b * x.mean())
    return (a, b) if math.isfinite(a) and math.isfinite(b) else None


def vix_residual_fit(pool: pd.DataFrame, min_families: int) -> "tuple[float, float] | None":
    """Linear fit beta_vix = a + b * vol_ann on the pool's family rows; None (the leg is neutral for the whole pool) when fewer than
    min_families families have both values, vol_ann has no finite non-zero variance, or the fit is not finite (owner 2026-12-05)."""
    if "beta_vix" not in pool.columns or "vol_ann" not in pool.columns:
        return None
    fam = _family_medians(pool, ["beta_vix", "vol_ann"])
    if len(fam) < min_families:
        return None
    return linear_fit(fam["vol_ann"].to_numpy(dtype=float), fam["beta_vix"].to_numpy(dtype=float))


def resolve_families(families) -> tuple:
    """The active families as a sorted tuple (None = shared.config.MACRO_LEGS_ACTIVE_FAMILIES); an unknown family raises (a typo must not
    silently run another experiment)."""
    fams = tuple(_config.MACRO_LEGS_ACTIVE_FAMILIES if families is None else families)
    bad = [f for f in fams if f not in FAMILIES]
    if bad or not fams:
        raise ValueError(f"macro leg families must be a non-empty subset of {FAMILIES}, got {fams!r}")
    return tuple(sorted(set(fams)))


def signature(families=None) -> dict:
    """Everything that can change a multiplier, for a cache key or a run manifest: the active families, the leg table, min_families, the cap."""
    return {"families": list(resolve_families(families)), "legs": {k: {kk: (list(vv) if isinstance(vv, tuple) else vv) for kk, vv in v.items()}
                                                                    for k, v in sorted(legs_config().items())},
            "min_families": int(_config.MACRO_LEGS_MIN_FAMILIES), "cap": list(_config.MACRO_LEGS_PRODUCT_CAP)}


def detail_factors(row: pd.Series, legs: "dict | None" = None) -> dict:
    """The factors of one fund's row of macro_leg_multipliers for the scorer's mult_detail: {'macro_<leg>': factor} for every leg that applied,
    plus 'macro_cap' = capped / raw product when the cap bound. Their product is exactly macro_mult (so pit_baselines.multiplier_variant stays
    exact); a fund with no leg gives {}."""
    legs = legs_config(legs)
    out = {f"macro_{name}": float(row[name]) for name in legs if float(row[name]) != 1.0}
    raw = float(np.prod([float(row[name]) for name in legs]))
    capped = float(row["macro_mult"])
    if raw != capped:
        out["macro_cap"] = capped / raw
    return out


def signal_values(pool: pd.DataFrame, signal: str, min_families: int) -> pd.Series:
    """Per-fund value of a leg's signal in one nature's pool (NaN where not computable)."""
    if signal == VIX_RESID:
        fit = vix_residual_fit(pool, min_families)
        if fit is None:
            return pd.Series(np.nan, index=pool.index)
        a, b = fit
        bv = pd.to_numeric(pool["beta_vix"], errors="coerce")
        vol = pd.to_numeric(pool["vol_ann"], errors="coerce")
        return (bv - (a + b * vol)).replace([np.inf, -np.inf], np.nan)
    if signal not in pool.columns:
        return pd.Series(np.nan, index=pool.index)
    return pd.to_numeric(pool[signal], errors="coerce").replace([np.inf, -np.inf], np.nan)


def _cut(pool: pd.DataFrame, values: pd.Series, q: float, min_families: int) -> "float | None":
    """Quantile q of the signal over one row per family (median of its classes); None below min_families families."""
    v = values.dropna()
    if v.empty:
        return None
    fam = v.groupby(_family_key(pool).loc[v.index]).median()
    if len(fam) < min_families:
        return None
    c = float(fam.quantile(q))
    return c if math.isfinite(c) else None


def leg_cutoffs(frame: pd.DataFrame, regime: str, *, legs: "dict | None" = None, families: "tuple | None" = None,
                min_families: "int | None" = None) -> dict:
    """{leg: {nature: cut or None}} for the legs that act in `regime` and whose family is active. Computed on this frame only."""
    legs = legs_config(legs)
    families = resolve_families(families)
    min_families = int(_config.MACRO_LEGS_MIN_FAMILIES if min_families is None else min_families)
    out: dict = {}
    if NATURE_COL not in frame.columns:
        return out
    for name, spec in legs.items():
        if spec["family"] not in families or regime not in spec["regimes"]:
            continue
        cuts = {}
        for nature, pool in frame.groupby(NATURE_COL, sort=True):
            if nature in spec.get("neutral_natures", ()):
                cuts[nature] = None
                continue
            cuts[nature] = _cut(pool, signal_values(pool, spec["signal"], min_families), float(spec["q"]), min_families)
        out[name] = cuts
    return out


def macro_leg_multipliers(frame: pd.DataFrame, regime: str, *, legs: "dict | None" = None, families: "tuple | None" = None,
                          min_families: "int | None" = None, cap: "tuple | None" = None) -> pd.DataFrame:
    """Per fund: macro_mult (product of the applied legs, clipped to cap) and one column per leg (its factor, 1.0 when not applied).
    A leg applies to a fund when its regime is active, its family is active, the fund's nature has a cut-off, and the fund's own signal
    is at or beyond the cut on the leg's tail."""
    legs = legs_config(legs)
    lo, hi = tuple(_config.MACRO_LEGS_PRODUCT_CAP if cap is None else cap)
    min_families = int(_config.MACRO_LEGS_MIN_FAMILIES if min_families is None else min_families)
    out = pd.DataFrame(1.0, index=frame.index, columns=list(legs))
    cuts = leg_cutoffs(frame, regime, legs=legs, families=families, min_families=min_families)
    if cuts:
        for nature, pool in frame.groupby(NATURE_COL, sort=True):
            for name, by_nature in cuts.items():
                cut = by_nature.get(nature)
                if cut is None:
                    continue
                spec = legs[name]
                v = signal_values(pool, spec["signal"], min_families)
                hit = (v <= cut) if spec["tail"] == "low" else (v >= cut)      # a comparison with NaN is False: no signal, no leg
                out.loc[hit[hit].index, name] = float(spec["mult"])
    out["macro_mult"] = out[list(legs)].prod(axis=1).clip(lower=lo, upper=hi)
    return out
