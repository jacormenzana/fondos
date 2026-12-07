#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
factsheet_m1_calibration.py -- FND-0484: calibrate the materiality of the M1 cross-checks (selection attributes vs the DB factsheet: FX trio, Credit_Quality). Read-only; a report
for a person (the decision record doc/audit/SOURCE_M1_FND-0484.md quotes it).

    python scripts/audit/p1/factsheet_m1_calibration.py                 # FX trio, universe funds, tables + 20 divergent ISINs per attribute
    python scripts/audit/p1/factsheet_m1_calibration.py --sample 50 --no-hedge

For each fund of the current universe it re-derives the primary value from the stored KIID text and the name (the same functions a P1 pass uses:
kiid_parser.resolve_fund_currency, kiid_parser.derive_hedging_policy, classify_utils.detect_asset_currency_from_kiid_text / _from_name), keeps the
funds whose stored value that derivation reproduces (EVIDENCED: M1 validates evidence only), and judges them against the latest factsheet edition with
proyecto1/core/source_m1.fx_judgements. Prints, per attribute, the outcome counts, the distance distribution and the proposed materiality
(shared/factsheet_evidence/calibrate). `--no-hedge` skips the per-ISIN parse of the stored factsheet texts (the hedge marker).
Exit codes: 0 report printed.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for _p in (ROOT, ROOT / "proyecto1"):          # kiid_parser imports its siblings as core.* (the pipeline's layout)
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

RC_OK = 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", type=int, default=20, help="divergent ISINs listed per attribute (default 20)")
    ap.add_argument("--no-hedge", action="store_true", help="skip the hedge marker (no parse of the stored factsheet texts)")
    args = ap.parse_args(argv)

    from shared.env_guard import require_db_driver
    require_db_driver()
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    from core.kiid_parser import derive_hedging_policy, resolve_fund_currency
    from core.classify_utils import detect_asset_currency_from_kiid_text, detect_asset_currency_from_name
    from proyecto1.harvest.p1_factsheet_sync import factsheet_hedge_evidence

    t0 = time.time()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT m.isin, m.fund_name, m.fund_currency, m.hedging_policy, m.asset_currency, k.raw_kiid_text, k.language"
            " FROM silver.fund_master m LEFT JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1"
            " WHERE m.in_current_universe = 1 ORDER BY m.isin").fetchall()
        ctx = m1.load_fx_context(conn, [r[0] for r in rows])
        conn.rollback()
        dists, states, bad = ({a: [] for a in m1.FX_ATTRIBUTES} for _ in range(3))
        n_hedge_reads = 0
        for isin, name, fcy, hp, acy, text, lang in rows:
            final = {"Fund_Currency": fcy, "Hedging_Policy": hp, "Asset_Currency": acy}
            derived = {"Fund_Currency": resolve_fund_currency(text, lang, name),
                       "Hedging_Policy": derive_hedging_policy(text, lang, name)[0],
                       "Asset_Currency": detect_asset_currency_from_kiid_text(text) or detect_asset_currency_from_name(name)}
            own = None
            if not args.no_hedge and m1.primary_state(hp, derived["Hedging_Policy"]) == sp.EVIDENCED:
                ev = factsheet_hedge_evidence(conn, isin)
                conn.rollback()
                n_hedge_reads += 1
                own = ev.get("own_names") if ev else None
            edition = ctx["currency"].get(isin)
            for j in m1.fx_judgements(isin, final=final, derived=derived, profile=ctx["profiles"].get(isin), own_names=own,
                                      currency_edition=edition):
                states[j.attribute].append(j.outcome if j.outcome != dv.SKIPPED else j.reason)
                if j.outcome == dv.SKIPPED and j.reason != "materiality_uncalibrated":
                    continue                      # not compared (the registry's materiality stays uncalibrated until this report is recorded)
                if j.attribute == "Fund_Currency":
                    d = dv.exact_distance(j.primary_value, j.secondary_value)
                elif j.attribute == "Hedging_Policy":
                    d = m1.hedging_distance(j.primary_value, j.secondary_value)
                else:
                    d = m1.asset_currency_distance(j.primary_value, edition)
                dists[j.attribute].append(d)
                if d:
                    bad[j.attribute].append((d, j))
    finally:
        conn.close()

    print(f"# FND-0484 M1 calibration, FX trio -- {len(rows)} universe funds, {n_hedge_reads} factsheet texts parsed, {time.time() - t0:.0f} s")
    print()
    for a in m1.FX_ATTRIBUTES:
        counts: dict = {}
        for k in states[a]:
            counts[k] = counts.get(k, 0) + 1
        print(f"## {a} (materiality in the registry: {sp.policy(a).materiality})")
        print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
        prop = cal.propose_numeric(dists[a], floor=0.5, q=0.95) if a == "Asset_Currency" else cal.propose_exact(dists[a])
        for line in cal.render(a, cal.distribution(dists[a]), prop):
            print(line)
        if a == "Asset_Currency":
            for t in (0.5, 0.6, 0.7, 0.8, 0.9):
                k, n, share = cal.rate_above(dists[a], t)
                print(f"  threshold {t:.1f}: {k} of {n} would emit ({100 * (share or 0):.1f} %)")
        for d, j in sorted(bad[a], key=lambda dj: (-dj[0], dj[1].isin))[: args.sample]:
            print(f"  {j.isin}: distance {d:.2f}; primary {j.primary_value!r} vs factsheet {j.secondary_value!r} (as_of {j.as_of})")
        print()
    _credit(args.sample)
    _srri(args.sample)
    _ogc(args.sample)
    _nature(args.sample)
    _fee(args.sample)
    _sector(args.sample)
    _ifocus(args.sample)
    _access(args.sample)
    _geo(args.sample)
    return RC_OK


def _credit(sample: int) -> None:
    """Credit_Quality: every universe fund whose stored pair is evidenced (source kiid / name) against its latest credit edition's own reading."""
    from datetime import date
    from shared.db import get_connection
    from shared import config as cfg, credit_breakdown as cb, source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        eds = cb.load_latest(conn, None, min_weight=cfg.CQ_EDITION_MIN_WEIGHT_PCT, sum_min=cfg.CQ_EDITION_SUM_MIN_PCT, sum_max=cfg.CQ_EDITION_SUM_MAX_PCT)
        rows = conn.execute("SELECT isin, fund_nature, credit_quality, credit_quality_source FROM silver.fund_master WHERE in_current_universe = 1"
                            " ORDER BY isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    params, today = cb.factsheet_params(), date.today()
    counts: dict = {}
    dists, bad = [], []
    for isin, nature, cq, src in rows:
        j = m1.cq_judgement(isin, value=cq, source=src, nature=nature, edition=eds.get(isin), params=params, today=today)
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance:
                bad.append((j.distance, j))
    print(f"## Credit_Quality (materiality in the registry: {sp.policy('Credit_Quality').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("Credit_Quality", cal.distribution(dists), cal.propose_exact(dists), note="steps on IG < Mixed < High Yield"):
        print(line)
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.0f} step(s); primary {j.primary_value!r} ({j.primary_source}) vs factsheet reading {j.secondary_value!r} (as_of {j.as_of})")
    print()



def _srri(sample: int) -> None:
    """SRRI: every universe fund's stored extraction (bronze KIID metadata: SRRI, SRRI_Validation_Status, the pass's proxy) against its latest
    factsheet profile risk_level, judged by source_m1.srri_judgement (PRIIPs KID only, CONFLICT abstains)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_srri_context(conn)
        rows = conn.execute("SELECT m.isin, m.srri, k.srri, k.srri_validation_status FROM silver.fund_master m "
                            "LEFT JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1 WHERE m.in_current_universe = 1 "
                            "ORDER BY m.isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    dists, bad = [], []
    for isin, final, extracted, status in rows:
        j = m1.srri_judgement(isin, final=final, extracted=extracted, validation_status=status, kid_format=ctx["kid_format"].get(isin),
                              profile=ctx["profiles"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance:
                bad.append((j.distance, j))
    print(f"## SRRI (materiality in the registry: {sp.policy('SRRI').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("SRRI", cal.distribution(dists), cal.propose_exact(dists), note="SRI steps, PRIIPs KID only"):
        print(line)
    print(f"divergent by 2+ steps: {sum(1 for d, _ in bad if d >= 2)}")
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.0f} step(s); KID {j.primary_value} vs factsheet {j.secondary_value} (as_of {j.as_of})")
    print()



def _ogc(sample: int) -> None:
    """Ongoing_Charge: every universe fund's STORED ratio (the value cost_scale.resolve_ongoing_charge wrote last; source 'stored') against its latest
    factsheet profile ogc_pct, judged by source_m1.ogc_judgement (PRIIPs KID only, relative gap)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_ogc_context(conn)
        rows = conn.execute("SELECT isin, ongoing_charge_recurrent FROM silver.fund_master WHERE in_current_universe = 1 ORDER BY isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    dists, bad = [], []
    for isin, value in rows:
        j = m1.ogc_judgement(isin, value=value, source="stored", kid_format=ctx["kid_format"].get(isin), profile=ctx["profiles"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance:
                bad.append((j.distance, j))
    print(f"## Ongoing_Charge (materiality in the registry: {sp.policy('Ongoing_Charge').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("Ongoing_Charge", cal.distribution(dists), cal.propose_numeric(dists, floor=0.10), note="relative gap, PRIIPs KID only"):
        print(line)
    for t in (0.10, 0.25, 0.50):
        k, n, share = cal.rate_above(dists, t)
        print(f"above {t:.2f}: {k} of {n}")
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.2f}; KID {j.primary_value} vs factsheet {j.secondary_value} (as_of {j.as_of})")
    print()



def _nature(sample: int) -> None:
    """Fund_Nature: every universe fund's stored nature against its latest asset edition, judged by source_m1.nature_judgement, with the documentary vote
    re-run on the stored KIID text and name (the pass's own re-derivation)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_nature_context(conn)
        rows = conn.execute("SELECT m.isin, m.fund_nature, m.fund_name, k.raw_kiid_text FROM silver.fund_master m "
                            "LEFT JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1 WHERE m.in_current_universe = 1 "
                            "ORDER BY m.isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    by_nature: dict = {}
    dists, bad = [], []
    for isin, final, name, text in rows:
        j = m1.nature_judgement(isin, final=final, documentary=m1.nature_documentary_vote(text, name), edition=ctx["asset"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            by_nature.setdefault(final, []).append(j.distance)
            if j.distance > 0:
                bad.append((j.distance, j))
    print(f"## Fund_Nature (materiality in the registry: {sp.policy('Fund_Nature').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("Fund_Nature", cal.distribution(dists), cal.propose_numeric(dists, floor=0.5), note="contradicting share of known assets"):
        print(line)
    for t in (0.25, 0.5, 0.75, 0.9):
        print(f"above {t:.2f}: " + ", ".join(f"{n} {cal.rate_above(v, t)[0]} of {len(v)}" for n, v in sorted(by_nature.items())))
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.2f}; {j.primary_value} vs equity share {j.secondary_value} (as_of {j.as_of})")
    print()



def _fee(sample: int) -> None:
    """One_Off_Fees (entry fee): every universe fund's STORED KID maximum entry fee against DB's latest applied entry fee, judged by source_m1.fee_judgement
    (PRIIPs KID only, one-sided excess in percentage points)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_fee_context(conn)
        rows = conn.execute("SELECT isin, entry_fee_pct_max FROM silver.fund_master WHERE in_current_universe = 1 ORDER BY isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    dists, bad = [], []
    for isin, value in rows:
        j = m1.fee_judgement(isin, extracted=value, kid_format=ctx["kid_format"].get(isin), terms=ctx["terms"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance:
                bad.append((j.distance, j))
    print(f"## One_Off_Fees, entry fee (materiality in the registry: {sp.policy('One_Off_Fees').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("One_Off_Fees", cal.distribution(dists), cal.propose_exact(dists), note="applied entry fee above the KID maximum, pp"):
        print(line)
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: +{d:.2f} pp; KID max {j.primary_value} vs DB applied {j.secondary_value} (as_of {j.as_of})")
    print()



def _sector(sample: int) -> None:
    """Sector_Focus: every universe fund's stored Sector_Focus against its latest sector edition, judged by source_m1.sector_judgement, with the documentary
    chain re-run on the stored KIID text and name (the pass's own re-derivation)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_sector_context(conn)
        rows = conn.execute("SELECT m.isin, m.sector_focus, m.fund_nature, m.fund_name, k.raw_kiid_text FROM silver.fund_master m "
                            "LEFT JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1 "
                            "WHERE m.in_current_universe = 1 AND m.sector_focus IS NOT NULL ORDER BY m.isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    dists, bad = [], []
    for isin, final, nature, name, text in rows:
        j = m1.sector_judgement(isin, final=final, documentary=m1.sector_documentary(name, text, nature), nature=nature, edition=ctx["sector"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance >= 0.5:
                bad.append((j.distance, j))
    print(f"## Sector_Focus (materiality in the registry: {sp.policy('Sector_Focus').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("Sector_Focus", cal.distribution(dists), cal.propose_numeric(dists, floor=0.75), note="largest GICS share outside the focus"):
        print(line)
    for t in (0.5, 0.6, 0.75, 0.9):
        print(f"above {t:.2f}: {cal.rate_above(dists, t)[0]} of {len(dists)}")
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.2f}; {j.primary_value} vs {str(j.secondary_value)[:60]} (as_of {j.as_of})")
    print()


def _ifocus(sample: int) -> None:
    """Investment_Focus: every universe fund's stored Investment_Focus against its latest sector edition, judged by source_m1.ifocus_judgement ('Broad'
    through EXC-IFOC-BROAD), with the documentary chain re-run on the stored KIID text and name."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_ifocus_context(conn)
        rows = conn.execute("SELECT m.isin, m.investment_focus, m.fund_nature, m.fund_name, k.raw_kiid_text FROM silver.fund_master m "
                            "LEFT JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1 "
                            "WHERE m.in_current_universe = 1 AND m.investment_focus IS NOT NULL ORDER BY m.isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    dists, bad = [], []
    for isin, final, nature, name, text in rows:
        theme, documentary = m1.ifocus_documentary(name, text, nature)
        j = m1.ifocus_judgement(isin, final=final, documentary=documentary, theme=theme, nature=nature, edition=ctx["sector"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance >= 0.75:
                bad.append((j.distance, j))
    print(f"## Investment_Focus (materiality in the registry: {sp.policy('Investment_Focus').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("Investment_Focus", cal.distribution(dists), cal.propose_numeric(dists, floor=0.9), note="largest GICS share of a Broad fund"):
        print(line)
    for t in (0.6, 0.75, 0.9, 0.95):
        print(f"above {t:.2f}: {cal.rate_above(dists, t)[0]} of {len(dists)}")
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.2f}; {j.primary_value} vs {str(j.secondary_value)[:60]} (as_of {j.as_of})")
    print()


def _access(sample: int) -> None:
    """Class_Access_KID: every universe fund's KID minimum (its stored KID text, read by kid_access_terms) against DB's latest factsheet minimum, judged by
    source_m1.access_judgement. WRONG_DOC excluded (its text is another fund's)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import calibrate as cal
    from shared.factsheet_evidence import divergence as dv
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_access_context(conn)
        rows = conn.execute("SELECT m.isin, k.raw_kiid_text FROM silver.fund_master m "
                            "JOIN bronze.fund_kiid_metadata k ON k.isin = m.isin AND k.kiid_class = 1 "
                            "WHERE m.in_current_universe = 1 AND COALESCE(k.kiid_status, '') <> 'WRONG_DOC' ORDER BY m.isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    dists, bad, units = [], [], []
    for isin, text in rows:
        j = m1.access_judgement(isin, kiid_text=text, terms=ctx["terms"].get(isin))
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        if j.distance is not None:
            dists.append(j.distance)
            if j.distance > 0:
                bad.append((j.distance, j))
        elif j.reason == "distance_abstains":
            units.append(j)
    print(f"## Class_Access_KID (materiality in the registry: {sp.policy('Class_Access_KID').materiality})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for line in cal.render("Class_Access_KID", cal.distribution(dists), cal.propose_numeric(dists, floor=0.5), note="relative gap of the minimum, same unit"):
        print(line)
    for t in (0.0, 0.1, 0.5, 0.9):
        print(f"above {t:.2f}: {cal.rate_above(dists, t)[0]} of {len(dists)}")
    for d, j in sorted(bad, key=lambda dj: (-dj[0], dj[1].isin))[:sample]:
        print(f"  {j.isin}: {d:.2f}; KID {j.primary_value} vs DB {j.secondary_value} (as_of {j.as_of})")
    print(f"unit mismatches (abstain): {len(units)}")
    for j in units[:sample]:
        print(f"  {j.isin}: KID {j.primary_value} vs DB {j.secondary_value}")
    print()



def _geo(sample: int) -> None:
    """Geography (development axis): every universe fund's STORED pair and Geography_Source (what the last P1 pass derived) against its latest geography
    edition, judged by source_m1.geo_judgement with FACTSHEET_M1_GEO_T_EM_BY_GROUP. Also reported, never judged: the Emerging share of the evidenced
    Emerging / Frontier pairs (the uncalibrated direction)."""
    from shared.db import get_connection
    from shared import source_policy as sp
    from shared.factsheet_evidence import divergence as dv
    from shared.geo_breakdown import NATURE_GROUP
    from proyecto1.core import source_m1 as m1
    conn = get_connection()
    try:
        ctx = m1.load_geo_context(conn)
        rows = conn.execute("SELECT isin, geography, development_status, geography_source, fund_nature FROM silver.fund_master "
                            "WHERE in_current_universe = 1 ORDER BY isin").fetchall()
        conn.rollback()
    finally:
        conn.close()
    counts: dict = {}
    by_group: dict = {}
    bad, em_side = [], []
    for isin, geo, dev, src, nature in rows:
        ed = ctx["geography"].get(isin)
        j = m1.geo_judgement(isin, geography=geo, development=dev, source=src, nature=nature, edition=ed, params=ctx["params"], t_em_by_group=ctx["t_em"])
        k = j.outcome if j.outcome != dv.SKIPPED else j.reason
        counts[k] = counts.get(k, 0) + 1
        g = NATURE_GROUP.get(nature or "")
        if j.distance is not None:
            n, d = by_group.get(g, (0, 0))
            by_group[g] = (n + 1, d + (j.outcome == dv.DIVERGED))
            if j.outcome == dv.DIVERGED:
                bad.append(j)
        elif m1.geo_state(src) == sp.EVIDENCED and dev in ("Emerging", "Frontier") and g:
            em = m1.geo_em_reading(ed, ctx["params"])
            if em is not None:
                em_side.append((em, g, isin, geo))
    print(f"## Geography, development axis (materiality in the registry: {sp.policy('Geography').materiality}; T_em {ctx['t_em']})")
    print("outcomes / skip reasons: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    for g, (n, d) in sorted(by_group.items(), key=lambda kv: str(kv[0])):
        print(f"  group {g}: {d} of {n} compared diverge")
    for j in sorted(bad, key=lambda j: (-j.distance, j.isin))[:sample]:
        print(f"  {j.isin}: em share {j.secondary_value} / T_em = {j.distance}; stored {j.primary_value} ({j.primary_source}, as_of {j.as_of})")
    em_side.sort()
    print(f"evidenced Emerging / Frontier pairs with a usable edition (not judged): {len(em_side)}; lowest Emerging shares:")
    for em, g, isin, geo in em_side[:sample]:
        print(f"  {isin}: em share {em} ({g}, stored {geo})")
    print()


if __name__ == "__main__":
    sys.exit(main())
