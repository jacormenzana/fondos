# Plan B4: currency labels, FX rate age and outliers, survivorship of the eligible pool

Decision record of plan package B4 (FND-0471 log 3233, FND-0436). One page, rewritten in place. Read-only work: no stored value, switch or scenario changed.
State of 2026-12-04, commit `e1b2200` (the backtest input), live database.

## Verdicts

| Check | Verdict | Evidence |
|---|---|---|
| C1 the 33 funds whose NAV rows carry another currency than `fund_currency` | **No conversion error.** 19 CORRECT (all 19 in universe), 14 EXCLUDED (`fund_currency` NULL, owner rule D3: out of EUR scoring; 12 out of universe, the 2 in universe are `WRONG_DOC`, out of scope by owner rule; no ticket), 0 WRONG | `out/audit/b4_fx/` |
| C2 age of the FX rate the EUR view applies | **PASS.** Monthly panel: oldest rate 3 days; daily panel: 4 days (Easter, Christmas); no row beyond the 7-day limit; month-end rows at most 3 days; every in-universe currency has rates (the 3 NULL-currency funds aside) | `out/audit/b4_fx/` |
| C3 outliers in the ECB rate series (USD, GBP, JPY, CHF, daily 1999-12..2026-12) | **PASS.** No calendar gap over 5 days; month-end series = last daily rate in every month; monthly averages vs FRED: median 0.04-0.06 %, max 0.68 % (USD, GBP, JPY; CHF has no independent series). The one-day moves flagged are real events (CHF 2011-08/09 and 2015-01-15, GBP 2016-06-24, JPY 2000-09-22 and 2008, USD 2008-12) | `out/audit/b4_fx/` |
| C4 survivorship, portfolio vs costed eligible pool (FND-0436) | **Not measurable, bounded.** The edge of the portfolio over the pool is erased by 0.12 % a year of unmeasured death loss on the portfolio alone; the -15 % cap is reached at 2.6 % a year (portfolio) and 2.2 % (pool) of even loss | `out/audit/b4_survivorship/` |

## C1: why the labels differ, and how the currency of the values was decided
`nav_currency` is not a fact from the source: the chart endpoint is asked for no currency (it returns the class's own currency) and the loader copies
`fund_master.fund_currency` into the label **at write time**; a delta update rewrites only the newest months. FND-0243 step 2 (2026-10-09) changed 83 + 10
currencies, so every one of the 33 funds switches label at 2026-09-30: older rows keep the old copy. The label is stale and cosmetic; the EUR view reads
`fund_currency`, never the label.

The currency of the values was decided from evidence independent of the label: the name (`detect_share_class_currency_from_name`), the KID currency, the
returns (unhedged classes only: an unhedged EUR class and an unhedged USD class of one fund have the same EUR-view return; the wrong hypothesis adds the FX
move, 2.0 % a month of tracking error against 0.02 %), and, for the 11 funds still undetermined, the source's own class currency (read-only probe, owner
authorisation of 2026-12-04, counted only when the source's security id equals `nav_sources.source_id`). **A hedged class cannot be decided from returns:**
an EUR-hedged class quoted in EUR and a USD class quoted in USD have the same raw series by construction (0.1 % a month apart here). Rule: two agreeing pieces
and no dissent, or the source outnumbering one dissent (named). Results: kid+name 6, name+source 8 (one with a dissenting KID), kid+returns 2, kid+source 2,
source only 1 (`LU0170475585`, "A(Mdis) USD").

## Findings that outlive the package
1. **EUR classes counted as not exposed while they carry USD (CONFIRMED, FND-0325).** Capital Group Global High Income Opportunities: `LU0817815839`
   and `LU0817816308` (stored `Hedged`), `LU0817817025` (`asset_currency` EUR) and `LU0110451209` (`asset_currency` NULL) are EUR classes with no currency
   hedge: the four move together within 0.02-0.11 % a month, and the first two within 0.46 % of the EUR view of the fund's USD class (ECB fixing
   vs valuation time), against 2.0 % for its EUR-hedged class `LU0817818007`. They carry the USD move. `shared/fx_exposure.fund_exposure_currency`
   returns None for all four, so the 30 % budget, the construction constraint and the promotion gate do not count them. All four in universe, none held
   (PRODUCTION, 12-04 DRAFT). The fix belongs to P1's `Hedging_Policy` / `Asset_Currency` classification (P#7). Logged on FND-0325.
   **FND-0325 audit of the 469 in-universe EUR classes stored `Hedged` (owner order 2026-12-04, priority HIGH; `scripts/audit/nav/fx_hedge_audit.py`, evidence
   `out/audit/fnd0325_hedge/`):** 15 EXPOSED (the same 15 over 60 and 120 months; 17 at 120), 338 NOT EXPOSED, 107 UNCERTAIN (85 equity: returns cannot
   settle them), 9 NOT TESTABLE (< 36 months); none WRONG_DOC. Method: the sibling test (an unhedged EUR class tracks the EUR view of the fund's non-EUR class,
   a hedged one its local return) and E = minus the summed betas on USD/GBP/JPY/CHF per EUR, against a measured ceiling (p90 of E over the sibling-hedged
   classes, 0.85); EXPOSED = E above it at 90 % confidence, or sibling-unhedged and E above it. The 15: M&G Global Dividend (5 classes), M&G North American
   Dividend, M&G Global Sustain Paris Aligned, Capital Group GHIO Z / ZD EUR, BGF World Bond E2, BGF Fixed Income Global Opportunities A2, BGF Dynamic High
   Income D, Janus Henderson Balanced A, AB Global High Yield A2, Invesco Environmental Climate Opportunities Bond E. **Held:** none in PRODUCTION or the
   newest DRAFT; `LU1797813448` and `LU1005243255` sit in two unpromoted DRAFTs of 2026-10-18.
2. **For B7 (log lines on FND-0471, no ticket):** (a) the stale label: relabel on a currency change or stop storing it; (b) `pit_backtest.series_stats`
   measures drawdown from the first month's value, so a loss in the first month is not counted (no effect on published figures: the first month, 2005-01,
   is a gain and the worst drawdown is in 2008); the B4 script counts from the starting wealth.

## C4: survivorship, live 84-month rule
Input: `3_Backtesting` month table of the 12-04 DRAFT at `e1b2200` (cold run, 638 s, read-only session, PIT cache in a scratch folder; 262 months,
2005-01..2026-10, 25 bp). Charges are assumptions (mortality x terminal loss, as FND-0436 log 3234), applied to both series.

| scenario | annual loss | DD portfolio | DD pool | Sharpe portfolio | Sharpe pool |
|---|---|---|---|---|---|
| as reported | 0 | -11.34 % | -12.19 % | 0.650 | 0.623 |
| 1.5 % x -5 %, even / crisis x3 | 0.08 % | -11.41 / -11.55 % | -12.26 / -12.39 % | 0.633 / 0.631 | 0.606 / 0.604 |
| 3 % x -12 %, even / crisis x3 | 0.36 % | -11.67 / -12.31 % | -12.51 / -13.14 % | 0.572 / 0.563 | 0.540 / 0.531 |
| 5 % x -20 %, even / crisis x3 | 1.00 % | -12.24 / -13.99 % | -13.14 / -15.02 % | 0.433 / 0.409 | 0.393 / 0.367 |

What the panel shows (a lower bound: the source drops a dead fund's history): no fund stops reporting before 2022; 7 stop in February 2022 (Russia and
Eastern Europe funds; one of them, `LU3261874021`, is the mirrored series of FND-0434), 3 in 2025, 38 in 2026 (NAV older than 3 months: stopped or lagging,
not separated). Of the 45 with 12 months before the stop, the median return was 5.5 points below the panel's median and the 10th percentile 37 points below.

Reading (an inference, not a measurement): the direction of the bias on the portfolio-minus-pool difference is **unknown**. An edge that 0.12 % a year of
differential loss would erase is not robust to survivorship, so the verdict stays "no demonstrable selection skill". Owner decision D6 (a dead-fund source,
FND-0436) is unchanged.

## Rerun
```
C:\Users\jacor\.conda\envs\des\python.exe -X utf8 scripts\audit\nav\fx_label_audit.py --probe-source
C:\Users\jacor\.conda\envs\des\python.exe -X utf8 scripts\audit\p3\survivorship_scenarios.py --backtest-csv out\audit\b4_survivorship\inputs\bt84_e1b2200_backtest.csv
```
A fresh backtest input: `out\audit\b4_survivorship\inputs\run_bt84.py` (the `--draft` report with every DB session read-only and the PIT cache redirected; it writes
next to itself). Tests: `proyecto2/tests/utils/test_fx_label_audit_b4.py`, `proyecto3/tests/test_survivorship_scenarios_b4.py`.
