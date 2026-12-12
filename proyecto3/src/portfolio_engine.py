# proyecto3/src/portfolio_engine.py
# -*- coding: utf-8 -*-
"""
Motor de seleccion y ponderacion de carteras -- nucleo puro, sin DB,
compartido entre PortfolioBuilder (portfolio_builder.py) y Backtester
(backtesting.py).

Fase 4 (P3 optimization plan, 2026-09-18) -- v2.0 release cut line: antes,
Backtester._build_weights_for_regime() era una segunda implementacion
independiente de "construir una cartera" (top-10 por score, pesos
proporcionales, SIN ningun limite -- ni tope del 20%, ni suelo del 3%, ni
max_same_nature, ni limite por gestora, ni dedup por familia, ni
histeresis, ni coste de rotacion), un P#11 textbook violation. El backtest
por tanto no probaba la cartera que PortfolioBuilder realmente construye,
lo que hacia inutilizable cualquier medicion de las Fases 5-7 (transiciones
difusas, penalizaciones suaves, etc.) contra ese backtest.

select_and_weight() es el unico punto donde vive la logica de
diversificacion + ponderacion; PortfolioBuilder y Backtester son ahora
adaptadores finos sobre DB que cargan candidatos y llaman aqui. El test de
paridad (proyecto3/tests/test_backtest_parity.py) es el invariante que
hace esto verificable: mismos candidatos + mismas constraints ->
exactamente el mismo mapa {isin: master_weight}.

Uso:
    from proyecto3.src.portfolio_engine import (
        PortfolioConstraints, select_and_weight
    )
    result = select_and_weight(candidates_by_sub, sub_weights, constraints)
"""

import logging
from dataclasses import dataclass

import pandas as pd

from proyecto3.src import manager_rule as _mr
from shared.config import P3_MANAGER_RULE, PORTFOLIO_WEIGHT_METHOD   # one source for the live builder and the backtesters (FND-0193, FND-0490)

logger = logging.getLogger(__name__)


# ============================================================
# Master-weight rounding (shared by PortfolioBuilder and Backtester)
# ============================================================

def cash_weight(master_weights) -> float:
    """Share of the portfolio not allocated to any fund (FND-0187): 1 - sum(master weights), floored at 0.

    Sub-portfolios with fewer than ceil(1/max_weight) eligible funds cannot reach 100% under the per-fund cap
    (clamp_and_renormalize), and a sub-portfolio with no eligible fund allocates nothing; both leave a residue
    that is held as an explicit cash line instead of breaching the cap. `master_weights` is an iterable of
    weights or a {isin: weight} mapping."""
    values = master_weights.values() if hasattr(master_weights, "values") else master_weights
    return max(0.0, round(1.0 - float(sum(values)), 4))


def round_master_weights(raw: list, decimals: int = 4) -> list:
    """Round master weights to `decimals` places so they SUM to the rounded total (FND-0169).

    Rounding every weight independently left the portfolio at 0.9999 (each weight is off by up to
    half a unit and the errors do not cancel). Largest-remainder rounding: floor every weight on the
    grid, then hand the leftover units (at most one each) to the weights with the largest discarded
    fractions; ties break on the id so the result does not depend on input order. No weight moves by
    more than one grid unit (0.0001 at 4 dp), far below any constraint tolerance.

    raw: list of (id, weight) pairs; id is the ISIN (used only as the tie-break).
    Returns the rounded weights in the same order as `raw`."""
    scale = 10 ** decimals
    exact = [float(w) * scale for _, w in raw]
    floors = [int(e + 1e-9) for e in exact]                 # +1e-9: 0.0576*1e4 must not become 575.99999
    target = int(round(sum(exact)))
    leftover = target - sum(floors)
    order = sorted(range(len(raw)), key=lambda i: (-(exact[i] - floors[i]), str(raw[i][0])))
    for i in order[:max(leftover, 0)]:
        floors[i] += 1
    return [f / scale for f in floors]


# ============================================================
# Constraints
# ============================================================

@dataclass(frozen=True)
class PortfolioConstraints:
    """
    Restricciones de construccion de cartera, agrupadas para que un solo
    objeto capture todo lo que select_and_weight() necesita -- incluye
    hysteresis_band aqui (no como parametro aparte) precisamente para que
    la Fase 7c pueda variar la banda por color de semaforo sin tener que
    enhebrar un parametro nuevo por toda la cadena de llamadas.
    """
    max_funds_per_sub:   int   = 10     # max fondos por sub-cartera
    max_weight_per_fund: float = 0.20   # max 20% en un solo fondo
    min_weight_per_fund: float = 0.03   # min 3% si el fondo entra
    max_same_nature:     int   = 5      # max fondos de la misma naturaleza por sub-cartera
    max_funds_per_mgr:   int   = 2      # max fondos de una misma gestora, global entre sub-carteras
    hysteresis_band:     float = 0.05   # bonus de score para titulares (ver select_candidates)
    # Peso maximo (dentro de cada sub-cartera, por tanto tambien en la maestra) de fondos con la columna `fx_exposed` verdadera; None = sin limite
    # (paridad con el Backtester, cuyos candidatos no traen la columna). Ver select_within_exposure.
    max_exposed_weight:  float | None = None
    # Metodo de ponderacion interna de assign_weights ("score_proportional"; cualquier otro valor = pesos iguales). FND-0193 SIMPLIFY: el
    # defecto es shared.config.PORTFOLIO_WEIGHT_METHOD ("equal"), la MISMA fuente que el constructor en vivo, para que el Backtester y el PIT
    # construyan lo que produccion construye (test_backtest_parity). El estudio FND-0193 nombra explicitamente el metodo de su modelo
    # pre-registrado ("score_proportional", pit_value.MODEL_WEIGHT_METHOD) para que las ejecuciones guardadas se reproduzcan.
    weight_method:       str = PORTFOLIO_WEIGHT_METHOD
    # FND-0444 + FND-0490: the manager rule (manager_rule.parse). "legacy" reads max_funds_per_mgr; any other value carries its own limit.
    manager_rule:        str = P3_MANAGER_RULE


DEFAULT_CONSTRAINTS = PortfolioConstraints()


# ============================================================
# Water-filling: pesos internos dentro de [lo, hi]
# ============================================================

def clamp_and_renormalize(
    weights: pd.Series,
    lo: float,
    hi: float,
    max_iter: int = 50,
) -> pd.Series:
    """
    Water-filling: ajusta `weights` para que cada valor quede en [lo, hi] y
    la suma se mantenga en 1.0, redistribuyendo el excedente/deficit de
    forma proporcional entre los miembros aun no fijados en cada iteracion.

    Movido aqui desde portfolio_builder.py en la Fase 4 (P#11/DRY) --
    Backtester tambien necesita esta misma logica de ponderacion interna
    para que sus carteras hipoteticas respeten las mismas cotas que las
    reales; portfolio_builder.py re-exporta este nombre para no romper el
    import existente en proyecto3/tests/test_portfolio_constraints.py.

    Precondicion de factibilidad: n*lo <= 1.0 <= n*hi (n = len(weights)).
    Con lo=0.03, hi=0.20, eso exige n in [5, 33].

    FND-0187: si n*hi < 1 (menos de 5 fondos con tope 20%) el tope se
    respeta de forma ESTRICTA: cada fondo recibe `hi` y los pesos suman
    n*hi < 1.0; el residuo 1 - sum(pesos) NO se reparte entre los fondos
    sino que queda como linea explicita de liquidez (ver cash_weight()).
    Antes se inflaban los pesos hasta el 25% (n=4) violando el tope. Los
    pesos devueltos son INTERNOS a la sub-cartera: el llamador los combina
    con el peso de regimen y calcula la liquidez a nivel master.

    Si n*lo > 1 (n > 33, imposible con max_funds_per_sub=10), o si el bucle
    no converge en max_iter (en un problema factible no deberia ocurrir
    nunca -- la redistribucion proporcional sobre un simplex 1-D converge
    monotonamente), se registra un ERROR y el residuo final se reparte
    proporcionalmente sobre el margen disponible (o, si no hay ningun
    margen, en proporcion a los pesos originales pre-clamp) en vez de
    volcarse entero sobre un unico fondo.
    """
    n = len(weights)
    if n == 0:
        return weights

    if n * hi < 1.0 - 1e-9:
        logger.warning(
            "clamp_and_renormalize: n=%d fondos con tope %.2f no cubren el 100%% -- tope estricto, "
            "%.1f%% de la sub-cartera queda en liquidez", n, hi, (1.0 - n * hi) * 100,
        )
        return pd.Series(float(hi), index=weights.index)

    w = weights.copy().astype(float)
    total = w.sum()
    if total <= 0:
        w[:] = 1.0 / n
        return w.round(4)

    w = w / total
    original = w.copy()

    if n * lo > 1.0 + 1e-9:
        logger.error(
            "clamp_and_renormalize: suelo infactible para n=%d fondos (lo=%s -> %.2f > 1.0). "
            "El resultado puede violar lo -- tratar esta sub-cartera como invalida.", n, lo, n * lo,
        )

    clamped_lo = pd.Series(False, index=w.index)
    clamped_hi = pd.Series(False, index=w.index)

    for _ in range(max_iter):
        new_lo = w < lo
        new_hi = w > hi
        if not new_lo.any() and not new_hi.any():
            break

        clamped_lo |= new_lo
        clamped_hi |= new_hi
        w[clamped_lo] = lo
        w[clamped_hi] = hi

        free_mask = ~(clamped_lo | clamped_hi)
        if not free_mask.any():
            break

        fixed_total = w[~free_mask].sum()
        remaining   = 1.0 - fixed_total
        free_sum    = w[free_mask].sum()
        if free_sum > 0:
            w[free_mask] = w[free_mask] / free_sum * remaining
        else:
            w[free_mask] = remaining / free_mask.sum()
    else:
        logger.error(
            "clamp_and_renormalize: no convergio en %d iteraciones (n=%d, lo=%s, hi=%s). Se usa la "
            "ultima iteracion -- tratar esta sub-cartera como invalida e investigar.", max_iter, n, lo, hi,
        )

    # Residual of a non-converged / infeasible problem (a converged one is 1.0 up to floating point): spread it over the headroom
    # BEFORE rounding. The previous code rounded first, corrected the 4-dp residual, and then rounded each weight AGAIN, which undid
    # the correction and left sub-portfolios summing to 1.0001 / 0.9999 (owner review 2026-10-11).
    diff = 1.0 - float(w.sum())
    if abs(diff) > 1e-9:
        headroom = (hi - w).clip(lower=0) if diff > 0 else (w - lo).clip(lower=0)
        if headroom.sum() > 0:
            w = w + headroom / headroom.sum() * diff
        elif original.sum() > 0:
            w = w + original / original.sum() * diff
        else:
            w = w + diff / len(w)

    # Largest-remainder rounding to 4 dp (same helper as the master weights, FND-0169): the weights SUM to the rounded total exactly,
    # and only a weight with a non-zero fractional part can receive the leftover unit, so a weight sitting on `lo` or `hi` never
    # crosses its bound (adjusting "the largest position" would breach the per-fund cap, which is where it usually sits).
    rounded = round_master_weights(list(zip(w.index, w.tolist())))
    return pd.Series(rounded, index=w.index, dtype=float)


# ============================================================
# Seleccion de candidatos por sub-cartera (diversificacion)
# ============================================================

def select_candidates(
    candidates: pd.DataFrame,
    constraints: PortfolioConstraints,
    *,
    exclude_isins: set | None = None,
    exclude_families: set | None = None,
    mgr_global: dict | None = None,
    incumbent_isins: frozenset | None = None,
    twins: dict | None = None,
) -> pd.DataFrame:
    """
    Selecciona los mejores fondos de UNA sub-cartera aplicando las
    restricciones de diversificacion, dado un frame de candidatos ya
    cargado (columnas requeridas: isin, score_total, fund_name,
    fund_nature, management_company, fund_family_id).

    exclude_isins/exclude_families/mgr_global se pasan y mutan por
    referencia entre llamadas sucesivas (una por sub-cartera) para que la
    exclusion sea GLOBAL entre sub-carteras, replicando exactamente el
    comportamiento de PortfolioBuilder.build() previo a la Fase 4.

    `twins` (FND-0444 fallback, proyecto3/src/duplicate_holdings.py): {isin: frozenset of share classes of the same sub-fund that the family key split};
    a candidate whose twin is already chosen (in any sub-portfolio: `exclude_isins`) is skipped. None or {} = the selection as before.

    `constraints.manager_rule` (FND-0490, manager_rule.py): `mgr_global` holds the count per key of the rule. A weight cap is not applied here (it needs the
    weights): select_within_exposure does it.

    Fase 4: extraido de portfolio_builder.py::_select_funds_for_subportfolio,
    que ahora es un adaptador fino que carga los candidatos desde fund_scores
    JOIN fund_master y delega aqui.
    """
    exclude_isins    = exclude_isins if exclude_isins is not None else set()
    exclude_families = exclude_families if exclude_families is not None else set()
    mgr_global       = mgr_global if mgr_global is not None else {}

    if candidates.empty:
        return pd.DataFrame()

    df = candidates.copy()
    df["score_total"] = df["score_total"].astype(float)

    # Histeresis: los titulares reciben un bonus de score para que los
    # retadores tengan que superarlos por un margen real antes de provocar
    # una rotacion. Los pesos finales siguen usando score_total (sin bonus).
    if incumbent_isins:
        is_inc = df["isin"].isin(incumbent_isins)
        df["effective_score"] = df["score_total"].where(
            ~is_inc,
            df["score_total"] * (1.0 + constraints.hysteresis_band),
        )
    else:
        df["effective_score"] = df["score_total"]

    rule = _mr.parse(constraints.manager_rule)
    if rule.legacy:
        df = df.sort_values("effective_score", ascending=False).reset_index(drop=True)
    else:                                                        # FND-0490: equal scores have a defined order
        df = df.sort_values(["effective_score", "isin"], ascending=[False, True]).reset_index(drop=True)
    mgr_limit = constraints.max_funds_per_mgr if rule.legacy else rule.limit

    selected     = []
    nature_count: dict[str, int] = {}

    def _norm_fallback(name: str) -> str:
        return " ".join((name or "").strip().split()[:3]).upper()

    for _, row in df.iterrows():
        if row["isin"] in exclude_isins:
            continue
        if twins and not exclude_isins.isdisjoint(twins.get(row["isin"], ())):
            continue

        nature = row["fund_nature"]
        mgr    = None if rule.caps_weight else rule.key(row["management_company"], row["isin"], nature)

        fam_id = row.get("fund_family_id")
        dedup_key = fam_id if (fam_id and str(fam_id).strip()) \
                    else _norm_fallback(row["fund_name"])

        if dedup_key and dedup_key in exclude_families:
            continue
        if nature_count.get(nature, 0) >= constraints.max_same_nature:
            continue
        if mgr is not None and mgr_global.get(mgr, 0) >= mgr_limit:
            continue

        selected.append(row)
        nature_count[nature] = nature_count.get(nature, 0) + 1
        if mgr is not None:
            mgr_global[mgr]  = mgr_global.get(mgr, 0) + 1
        if dedup_key:
            exclude_families.add(dedup_key)
        exclude_isins.add(row["isin"])

        if len(selected) >= constraints.max_funds_per_sub:
            break

    return pd.DataFrame(selected) if selected else pd.DataFrame()


def select_within_exposure(
    candidates: pd.DataFrame,
    constraints: PortfolioConstraints,
    *,
    exclude_isins: set | None = None,
    exclude_families: set | None = None,
    mgr_global: dict | None = None,
    incumbent_isins: frozenset | None = None,
    twins: dict | None = None,
    sub_weight: float | None = None,
) -> pd.DataFrame:
    """select_candidates + el limite de exposicion (constraints.max_exposed_weight sobre la columna booleana `fx_exposed`).

    Mandato 2026-10-11 (presupuesto de divisa no-EUR): una cartera construida solo por score llego a 79% en divisa USD porque los multiplicadores
    de regimen premiaban a todos los fondos USD a la vez. Un limite por fondo no acota esa concentracion (nueve fondos que comparten un factor
    pasan cada uno su propio filtro), asi que el limite es de cartera: se selecciona, se ponderan los elegidos y, mientras el peso expuesto
    exceda el presupuesto, se descarta el fondo expuesto de MENOR score y se vuelve a seleccionar (entran los siguientes candidatos, expuestos o
    no, bajo las mismas restricciones de diversificacion). Determinista: cada vuelta quita un candidato, asi que termina; si no quedan fondos
    no expuestos suficientes el residuo queda como liquidez (cash_weight) en vez de romper el presupuesto.

    Sin limite o sin la columna `fx_exposed` equivale exactamente a select_candidates (paridad con el Backtester). El estado compartido
    (exclude_*, mgr_global) solo se muta con la seleccion FINAL, no con las pruebas descartadas.

    Weight cap per house (manager_rule weight:X, FND-0490): the same loop. `sub_weight` is this sub-portfolio's share of the master portfolio and
    `mgr_global` the master weight each house already holds; while a house is above X its lowest-scored fund here is dropped. The currency budget goes first."""
    budget = constraints.max_exposed_weight
    rule = _mr.parse(constraints.manager_rule)
    fx_limited = budget is not None and "fx_exposed" in candidates.columns
    if rule.caps_weight and sub_weight is None:
        raise ValueError("manager rule weight:X needs sub_weight, the sub-portfolio's share of the master portfolio")
    if candidates.empty or not (fx_limited or rule.caps_weight):
        return select_candidates(candidates, constraints, exclude_isins=exclude_isins, exclude_families=exclude_families,
                                 mgr_global=mgr_global, incumbent_isins=incumbent_isins, twins=twins)

    exclude_isins    = exclude_isins if exclude_isins is not None else set()
    exclude_families = exclude_families if exclude_families is not None else set()
    mgr_global       = mgr_global if mgr_global is not None else {}

    pool = candidates
    while True:
        trial = select_candidates(
            pool, constraints, exclude_isins=set(exclude_isins), exclude_families=set(exclude_families),
            mgr_global=dict(mgr_global), incumbent_isins=incumbent_isins, twins=twins)
        if trial.empty:
            break
        weights = assign_weights(trial, constraints)["weight"]
        victim = None
        if fx_limited:
            exposed = trial["fx_exposed"].astype(bool)
            if float(weights[exposed].sum()) > budget + 1e-9:
                victim = _lowest_scored(trial.loc[exposed])
                logger.info("[FX-BUDGET] exposed weight %.1f%% > %.0f%%: dropping %s (lowest-scored exposed fund)",
                            100.0 * float(weights[exposed].sum()), 100.0 * budget, victim)
        if victim is None and rule.caps_weight:
            victim = _house_weight_victim(trial, weights, rule, mgr_global, sub_weight)
        if victim is None:
            break
        pool = pool[pool["isin"] != victim]

    # Commit: the same deterministic selection, now over the final pool, on the real shared state.
    selected = select_candidates(pool, constraints, exclude_isins=exclude_isins, exclude_families=exclude_families,
                                 mgr_global=mgr_global, incumbent_isins=incumbent_isins, twins=twins)
    if rule.caps_weight and not selected.empty:
        weights = assign_weights(selected, constraints)["weight"]
        for house, held in weights.groupby(_houses(selected, rule)).sum().items():
            mgr_global[house] = mgr_global.get(house, 0.0) + sub_weight * float(held)
    return selected


def _lowest_scored(rows: pd.DataFrame) -> str:
    return rows.sort_values(["score_total", "isin"], ascending=[True, True]).iloc[0]["isin"]


def _houses(rows: pd.DataFrame, rule: "_mr.ManagerRule") -> pd.Series:
    return pd.Series([rule.key(m, i, n) for m, i, n in zip(rows["management_company"], rows["isin"], rows["fund_nature"])], index=rows.index)


def _house_weight_victim(trial: pd.DataFrame, weights: pd.Series, rule: "_mr.ManagerRule", held: dict, sub_weight: float) -> "str | None":
    """The fund to drop so that no house exceeds the weight cap, or None: the lowest-scored fund of the house furthest above it (ties: house name)."""
    houses = _houses(trial, rule)
    total = {h: held.get(h, 0.0) + sub_weight * float(w) for h, w in weights.groupby(houses).sum().items()}
    over = sorted(((-t, h) for h, t in total.items() if t > rule.limit + _mr.WEIGHT_TOLERANCE))
    if not over:
        return None
    victim = _lowest_scored(trial.loc[houses == over[0][1]])
    logger.info("[HOUSE-WEIGHT] %s %.1f%% > %.0f%%: dropping %s (its lowest-scored fund)", over[0][1], -100.0 * over[0][0], 100.0 * rule.limit, victim)
    return victim


def assign_weights(
    df: pd.DataFrame,
    constraints: PortfolioConstraints,
    method: str = "score_proportional",
) -> pd.DataFrame:
    """
    Asigna pesos internos a los fondos seleccionados de una sub-cartera.
    Los pesos suman 1.0, cada uno dentro de
    [constraints.min_weight_per_fund, constraints.max_weight_per_fund]
    siempre que el numero de fondos lo permita (ver clamp_and_renormalize).

    Fase 4: extraido de portfolio_builder.py::_assign_weights.
    """
    if df.empty:
        return df

    df = df.copy()
    method = method if method != "score_proportional" else constraints.weight_method

    if method == "score_proportional":
        total_score = df["score_total"].sum()
        if total_score > 0:
            df["weight"] = df["score_total"] / total_score
        else:
            df["weight"] = 1.0 / len(df)
    else:
        df["weight"] = 1.0 / len(df)

    df["weight"] = clamp_and_renormalize(
        df["weight"], constraints.min_weight_per_fund, constraints.max_weight_per_fund
    )

    return df


def select_and_weight(
    candidates_by_sub: dict[str, pd.DataFrame],
    sub_weights: dict[str, float],
    constraints: PortfolioConstraints = DEFAULT_CONSTRAINTS,
    incumbents: dict[str, frozenset] | None = None,
    twins: dict | None = None,
) -> dict[str, pd.DataFrame]:
    """
    Orquesta la seleccion + ponderacion de TODAS las sub-carteras dadas,
    aplicando exclusion cruzada (un fondo/familia/gestora usado en una
    sub-cartera no puede reaparecer en otra).

    Parametros:
        candidates_by_sub: {sub_name: DataFrame de candidatos elegibles},
                            columnas isin/score_total/fund_name/
                            fund_nature/management_company/fund_family_id.
        sub_weights:        {sub_name: peso de regimen}. Una sub-cartera
                            con peso 0 se omite.
        incumbents:         {sub_name: frozenset(isins titulares)},
                            opcional -- para el bonus de histeresis.
        twins:              see select_candidates (None = no duplicate rule).

    Devuelve {sub_name: DataFrame} con columna "weight" (peso INTERNO
    dentro de la sub-cartera, no el peso master); el caller combina con
    sub_weights[sub_name] para obtener el peso master.

    Este es el nucleo unico que tanto PortfolioBuilder.build() como
    Backtester._build_weights_for_regime() invocan -- el invariante que
    hace esto verificable es el test de paridad
    (test_backtest_parity.py): mismos candidatos_by_sub + mismas
    sub_weights + mismas constraints -> exactamente el mismo resultado,
    sin importar cual de los dos callers lo invoque.
    """
    incumbents = incumbents or {}
    result: dict[str, pd.DataFrame] = {}

    isins_used: set = set()
    families_used: set = set()
    mgr_used: dict[str, int] = {}

    for sub_name, regime_weight in sub_weights.items():
        if regime_weight == 0:
            continue

        candidates = candidates_by_sub.get(sub_name, pd.DataFrame())
        selected = select_within_exposure(
            candidates, constraints,
            exclude_isins=isins_used,
            exclude_families=families_used,
            mgr_global=mgr_used,
            incumbent_isins=incumbents.get(sub_name),
            twins=twins,
            sub_weight=float(regime_weight),
        )
        if selected.empty:
            result[sub_name] = selected
            continue

        result[sub_name] = assign_weights(selected, constraints)

    return result
