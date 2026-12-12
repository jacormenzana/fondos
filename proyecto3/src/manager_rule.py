"""
proyecto3/src/manager_rule.py -- the manager rule of the portfolio construction, one definition for the live builder and the PIT (FND-0490 + FND-0444).

Why one switch: FND-0444 (two share classes of one sub-fund held together) and FND-0490 (the per-manager cap) both key on "the same manager" and the
owner releases them together (FND-0490 log 3724, constraint 1). `shared.config.P3_MANAGER_RULE` is that switch:

    legacy          the construction before the batch, bit for bit: raw `management_company` string, two funds per manager, each fund counted twice by
                    the live builder, no ISIN tie-break, no duplicate rule in the PIT
    none            no house cap (the duplicate rule only)
    count:N         at most N funds per house in the whole portfolio
    house_nature:N  at most N funds per (house, Fund_Nature) in the whole portfolio
    weight:X        a house holds at most the fraction X of the master portfolio (0.12 = 12 %)

Every value but `legacy` also turns on: the house key (shared/manager_groups.py) in the duplicate rule and its promotion gate, one count per fund, and
the tie-break score descending then ISIN ascending.

Two keys, on purpose (compact audit, doc/backlog/PKG_P3_JANUARY_MODEL.md section 2): the cap gives each fund of a hosting ManCo its own house
(manager_groups.group_key); the duplicate rule must still compare two classes hosted by one ManCo (manager_groups.twin_key).
Pure; no DB.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Optional

from shared.manager_groups import group_key

LEGACY, NONE, COUNT, HOUSE_NATURE, WEIGHT = "legacy", "none", "count", "house_nature", "weight"
_WITH_LIMIT = (COUNT, HOUSE_NATURE, WEIGHT)
WEIGHT_TOLERANCE = 1e-9


@dataclass(frozen=True)
class ManagerRule:
    kind: str
    limit: Optional[float] = None

    @property
    def legacy(self) -> bool:
        return self.kind == LEGACY

    @property
    def caps_weight(self) -> bool:
        return self.kind == WEIGHT

    def key(self, manager, isin, nature):
        """What this rule limits for one fund (the key of the shared state), or None when the rule has no cap."""
        if self.kind == NONE:
            return None
        if self.kind == LEGACY:
            return manager or "Desconocida"
        house = group_key(manager, isin)
        return (house, nature) if self.kind == HOUSE_NATURE else house

    def describe(self) -> str:
        return {LEGACY: "tope por gestora (regla anterior)", NONE: "sin tope por casa",
                COUNT: f"tope de {self.limit:g} fondos por casa" if self.limit else "",
                HOUSE_NATURE: f"tope de {self.limit:g} fondos por casa y naturaleza" if self.limit else "",
                WEIGHT: f"tope del {self.limit:.0%} del peso por casa" if self.limit else ""}[self.kind]


@lru_cache(maxsize=None)
def parse(text: str) -> ManagerRule:
    """The rule a string names. Raises ValueError on anything else: a typo must never build a portfolio under another rule."""
    raw = str(text).strip()
    kind, sep, value = raw.partition(":")
    if kind in (LEGACY, NONE) and not sep:
        return ManagerRule(kind)
    if kind in _WITH_LIMIT and sep:
        try:
            limit = float(value)
        except ValueError:
            limit = math.nan
        if kind == WEIGHT and 0.0 < limit <= 1.0:
            return ManagerRule(kind, limit)
        if kind != WEIGHT and limit >= 1 and limit == int(limit):
            return ManagerRule(kind, int(limit))
    raise ValueError(f"manager rule {text!r}: expected legacy, none, count:N, house_nature:N (N a whole number >= 1) or weight:X (0 < X <= 1)")


def load_by_key(rule: ManagerRule, holdings: Iterable[tuple]) -> dict:
    """{key: [(isin, amount)]} of `holdings` = (isin, manager, nature, master_weight); amount = the master weight for weight:X, else 1."""
    out: dict = {}
    for isin, manager, nature, weight in holdings:
        key = rule.key(manager, isin, nature)
        if key is not None:
            out.setdefault(key, []).append((isin, float(weight) if rule.caps_weight else 1.0))
    return out


def breaches(rule: ManagerRule, holdings: Iterable[tuple], tolerance: float = WEIGHT_TOLERANCE) -> dict:
    """{key: sorted isins} of the keys above the limit of a non-legacy rule; {} when the portfolio respects it."""
    if rule.limit is None:
        return {}
    return {k: sorted(i for i, _ in v) for k, v in load_by_key(rule, holdings).items() if sum(a for _, a in v) > rule.limit + tolerance}


def refusal(rule: ManagerRule, held: Iterable[tuple], new: tuple) -> Optional[str]:
    """Why `new` cannot join `held` under a non-legacy rule (both in the row form of load_by_key), or None. Only the key of `new` is judged."""
    key = rule.key(new[1], new[0], new[2])
    return rule.describe() if key is not None and key in breaches(rule, [*held, new]) else None
