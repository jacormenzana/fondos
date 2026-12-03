# -*- coding: utf-8 -*-
"""Pure tests of the other fields of DB's monthly factsheet (FND-0476, proyecto1/harvest/fmdb_fields.py). No DB, no network (R-7).

Fixtures are trimmed from a real stored text (LU0232465467, edition 11/11/2026); values and layout are kept, filler lines dropped."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from proyecto1.core.classify_utils import normalize_factsheet_label  # noqa: E402
from proyecto1.harvest.fmdb_fields import (PROFILE_KEYS, STAT_KEYS, is_empty, kid_pairs, parse_breakdowns, parse_fields,  # noqa: E402
                                           parse_header, parse_holdings, parse_stats, risk_level, summarise_pairs)

HEADER = """PRODUCT REPORT
AB SICAV I - GLOBAL VALUE PORTFOLIO 'A' (EUR) ACC LU0232465467 11/11/2026
INVESTMENT OBJECTIVE
equity securities that are determined by the Investment Manager to be undervalued. The portfolios will invest RISK LEVEL 1-7
primarily in diversified portfolios of equity securities from around the world, including the United States. The Portfolios' Low 3 4 High
CODE TYPE SHARE INCEPTION CURRENCY TIME HORIZON OF
THE INVESTMENT
ISIN LU0232465467 ACCUMULATION 04/24/2001 EUR
5 years
DB CODE 07669
FUND MGMT. CO. ALLIANCEBERNSTEIN (LU) MINIMUM INVESTMENT AUM
LEGAL STRUCTURE -
AUM DATE 11/06/2026
CNMV 444 INITIAL 2,000 EUR
FUND 725.56055 (mill.) USD
SUBSEQUENT 750 EUR CLASS 7.82150 (mill.) EUR
FEES DB CLASSIFICATION
SUSCRIPTION APPLIED IN DB* 0% MANAGEMENT 1.50% RISK PROFILE RISKY
REDEMPTION APPLIED IN DB* 0% DISTRIBUTIONS 0.00% COMPLEXITY PROFILE / MUTUAL FUND'S FAMILY
PERFORMANCE*** 0.00% PRODUCT FAMILY
OGC** (02/25/2026) 1.79% COMPLEXITY INDICATOR NO
* The commission indicated may be less than the maximum commission allowed by the sales prospectus of the Fund Manager.
"""

STATS = """STATISTICS
Source: Allfunds Bank
Performance
Risk / Performance [ 3 Years]
0
8
Fund
Benchmark
Volatility
13.53%
13.17%
Sharpe Ratio
1.38
1.27
Max.
Drawdown
-25.69%
-26.12%
Correlation
0.80
Beta
0.82%
Alpha
4.92%
T.E.
8.41%
Info Ratio
0.23
TOP 10 HOLDINGS
1.Shell PLC
3.34
2.Microsoft Corp
3.10
3.Taiwan Semiconductor Manufacturing Co

2.54
Total
8.98
Geographic Breakdown
Data to 09/2026
Source Allfunds Bank
55,27%
55,27%
10,86%
10,86% 1,58%
1,58%
United States
55.27%
Korea (Republic
of)
10.86%
056
1.58%
Credit Quality
Data to 09/2026
Source Allfunds Bank
77,64%
77,64%
850
77.64%
AA-
5.51%
"""


def test_risk_level_is_the_digit_that_is_not_the_template_three():
    assert risk_level([3, 4]) == 4
    assert risk_level([4, 3]) == 4
    assert risk_level([3]) == 3
    assert risk_level([3, 3]) == 3
    assert risk_level([6]) == 6
    assert risk_level([]) is None
    assert risk_level([2, 5]) is None


def test_header_fields():
    h = parse_header(HEADER)
    assert (h["share_type"], h["inception_date"], h["currency"]) == ("ACCUMULATION", "2001-04-24", "EUR")
    assert h["horizon_years"] == 5.0
    assert h["risk_level"] == 4
    assert h["aum_date"] == "2026-11-06"
    assert (h["aum_fund_mill"], h["aum_fund_ccy"]) == (725.56055, "USD")
    assert (h["aum_class_mill"], h["aum_class_ccy"]) == (7.8215, "EUR")
    assert (h["mgmt_fee_pct"], h["ogc_pct"], h["ogc_date"], h["perf_fee_pct"]) == (1.5, 1.79, "2026-02-25", 0.0)
    assert (h["db_risk_profile"], h["complexity"]) == ("RISKY", "NO")


def test_header_dates_are_us_order():
    h = parse_header(HEADER.replace("04/24/2001", "12/31/1999").replace("AUM DATE 11/06/2026", "AUM DATE 10/30/2026"))
    assert (h["inception_date"], h["aum_date"]) == ("1999-12-31", "2026-10-30")
    assert parse_header(HEADER.replace("04/24/2001", "24/04/2001")).get("inception_date") is None


def test_header_variants():
    fused = HEADER.replace("Low 3 4 High", "Low 34 High")
    assert parse_header(fused)["risk_level"] == 4
    own_line = HEADER.replace("The Portfolios' Low 3 4 High", "The Portfolios'\n3 6")
    assert parse_header(own_line)["risk_level"] == 6
    assert parse_header(HEADER.replace("5 years", "18 months"))["horizon_years"] == 1.5
    t = HEADER.replace("FUND 725.56055 (mill.) USD", "FUND 1,234.56789 (mill.) EUR")
    assert parse_header(t)["aum_fund_mill"] == 1234.56789
    none_printed = HEADER.replace("MANAGEMENT 1.50%", "MANAGEMENT -").replace("OGC** (02/25/2026) 1.79%", "OGC** (-) -")
    h = parse_header(none_printed)
    assert "mgmt_fee_pct" not in h and "ogc_pct" not in h and "ogc_date" not in h


def test_header_does_not_take_the_fund_manager_line_as_aum():
    t = HEADER.replace("FUND 725.56055 (mill.) USD\n", "")
    assert "aum_fund_mill" not in parse_header(t)


def test_stats():
    s = parse_stats(STATS)
    assert (s["volatility"], s["volatility_bench"]) == (13.53, 13.17)
    assert (s["sharpe"], s["sharpe_bench"]) == (1.38, 1.27)
    assert (s["max_dd"], s["max_dd_bench"]) == (-25.69, -26.12)
    assert (s["correlation"], s["beta"], s["alpha"], s["te"], s["info_ratio"]) == (0.8, 0.82, 4.92, 8.41, 0.23)


def test_stats_drawdown_inline_and_no_benchmark():
    s = parse_stats(STATS.replace("Max.\nDrawdown\n", "Max. Drawdown -25.69%\n").replace("-25.69%\n-26.12%", "-26.12%", 1)
                    .replace("1.38\n1.27\n", "1.38\n"))
    assert (s["max_dd"], s["max_dd_bench"]) == (-25.69, -26.12)
    assert s["sharpe"] == 1.38 and "sharpe_bench" not in s


def test_holdings_reconcile_with_the_printed_total():
    rows = parse_holdings(STATS)
    assert [(r["rank"], r["name"], r["weight_pct"]) for r in rows] == [
        (1, "Shell PLC", 3.34), (2, "Microsoft Corp", 3.10), (3, "Taiwan Semiconductor Manufacturing Co", 2.54)]
    assert parse_holdings(STATS.replace("Total\n8.98", "Total\n9.98")) == []
    padded = STATS.replace("Shell PLC\n", "Shell PLC  \n").replace("Total\n", "Total  \n")   # the PDF text pads both with spaces
    assert len(parse_holdings(padded)) == 3
    assert parse_holdings("STATISTICS\nno holdings here") == []


def test_breakdowns_skip_chart_lines_and_keep_raw_codes():
    rows = parse_breakdowns(STATS)
    geo = [r for r in rows if r["section"] == "geography"]
    assert [(r["rank"], r["label_raw"], r["label"], r["weight_pct"]) for r in geo] == [
        (1, "United States", "United States", 55.27), (2, "Korea (Republic of)", "Korea (Republic of)", 10.86), (3, "056", "Belgium", 1.58)]
    assert {r["data_as_of"] for r in rows} == {"2026-09-01"}
    credit = [(r["label_raw"], r["label"], r["weight_pct"]) for r in rows if r["section"] == "credit"]
    assert credit == [("850", None, 77.64), ("AA-", "AA-", 5.51)]


def test_parse_fields_shape_and_empty():
    f = parse_fields(["page 0", STATS], {0: HEADER})
    assert set(f["profile"]) == set(PROFILE_KEYS) | set(STAT_KEYS)
    assert f["profile"]["risk_level"] == 4 and f["profile"]["beta"] == 0.82
    assert len(f["holdings"]) == 3 and len(f["breakdowns"]) == 5
    assert parse_fields(["page 0", STATS], {"0": HEADER})["profile"]["currency"] == "EUR"
    assert not is_empty(f)
    assert is_empty(parse_fields([], {}))
    assert is_empty(parse_fields(None, None))


@pytest.mark.parametrize("section, raw, expected", [
    ("geography", "036", "Australia"), ("geography", "531", "Curacao"), ("geography", "999", None), ("credit", "850", None),
    ("sector", "  Health   Care ", "Health Care"), ("geography", "", None), ("geography", None, None)])
def test_normalize_factsheet_label(section, raw, expected):
    assert normalize_factsheet_label(section, raw) == expected


KID = {"fund_currency": "EUR ", "accumulation_policy": "Accumulation", "recommended_holding_period": 5, "ongoing_charge_recurrent": 0.0179,
       "srri": 4, "management_fee_pct": 1.79}


def test_kid_pairs_agree_on_the_fixture_document():
    p = parse_fields(["page 0", STATS], {0: HEADER})["profile"]
    assert kid_pairs(p, KID) == {"currency": True, "share_type": True, "horizon": True, "ogc": True, "risk_level": True, "mgmt_fee_le_kid_cost": True}


def test_kid_pairs_flag_each_disagreement_and_skip_missing_sides():
    p = {"currency": "USD", "share_type": "INCOME", "horizon_years": 3.0, "ogc_pct": 2.10, "risk_level": 6, "mgmt_fee_pct": 1.90}
    assert kid_pairs(p, KID) == {"currency": False, "share_type": False, "horizon": False, "ogc": False, "risk_level": False,
                                 "mgmt_fee_le_kid_cost": False}
    assert kid_pairs({"ogc_pct": 1.95}, KID) == {"ogc": True}                     # within 0.20 pp
    assert kid_pairs(p, {"accumulation_policy": None}) == {}
    assert kid_pairs({"share_type": "OTHER"}, KID) == {}


def test_summarise_pairs_counts_and_samples():
    s = summarise_pairs({"B": {"ogc": False}, "A": {"ogc": False, "currency": True}, "C": {"ogc": True}}, sample=1)
    assert s == {"ogc": {"compared": 3, "disagree": 2, "sample": ["A"]}, "currency": {"compared": 1, "disagree": 0, "sample": []}}


def test_the_no_date_placeholder_is_null():
    h = parse_header(HEADER.replace("04/24/2001", "01/01/1901"))
    assert h["inception_date"] is None and h["share_type"] == "ACCUMULATION" and h["currency"] == "EUR"
