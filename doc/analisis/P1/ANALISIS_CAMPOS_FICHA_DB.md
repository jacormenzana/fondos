# DB factsheet fields beyond the access terms (FND-0476)

One page, rewritten in place. Source: DB's monthly factsheet (catalogue `codSus = FMDB`), stored text in `bronze.fund_factsheet_text` (FND-0475; decision record
`ANALISIS_CLASE_ACCESO_MINIMO.md`). Owner rulings of 2026-12-02: fields that the KIID or P2 already give are **audit only** (a disagreement is a DQ flag, never an
overwrite); the breakdowns and AUM are stored as new data; no `fund_master` write; any use in classification needs an old-vs-new measurement first.

## Owner decisions (2026-12-03, all three proposals approved)
1. **Management fee: new data.** P1's `Management_Fee_Pct` equals `100 x Ongoing_Charge_Recurrent` in 2,843 of 2,845 active funds with both values: the PRIIPs KID's
   "management fees and other administrative or operating costs" row is the ongoing charge, not the pure fee. The factsheet's `MANAGEMENT` fee (lower in 95% of the 2,844
   compared, median 0.82 x) is stored as the class's pure management fee, linked as an audit pair with the KID value, never written over it. Documented in
   `MODELO_SEMANTICO.md` §9 and the `SCHEMA_REFERENCE.md` row of `Management_Fee_Pct`.
2. **Beta, alpha, tracking error and information ratio: new data, no cross-audit.** P2 models only macro betas. Beta is parsed as a plain coefficient although it is printed
   with a `%` sign (median 0.52).
3. **Sharpe and maximum drawdown: stored as factsheet data, not audited against P2** (methodological divergence: P2 uses monthly returns and a 4% risk-free rate,
   `RISK_FREE_RATE_ANN`; Sharpe median gap 0.70, correlation -0.12; P2's 3-year drawdown about 0.7 x the factsheet's). **The statistical audit against P2 covers volatility only.**

## Phase A result (2026-12-03, read-only, 2,942 stored texts, all EN, 4 pages each)
Scratch parser (session-only): header from pdfplumber's layout text of page 0, statistics, top 10 and breakdowns from PyMuPDF's plain text of the statistics page.
Evidence: `out/audit/factsheet_fields/phaseA_parsed.json` (git-ignored).

| Field | Coverage | Agreement (audit only) |
|---|---|---|
| Currency | 100% | `fund_currency` 99.8% (2,935 of 2,940) |
| Share type (`ACCUMULATION` / `INCOME`) | 100% | `Accumulation_Policy` 97.4% (2,124 of 2,180) |
| Inception date | 100% | none in P1 |
| Time horizon (years) | 91.3% | `Recommended_Holding_Period` 95.4% (1,347 of 1,412) |
| Risk level | 94.4% | the template prints a light `3` in every document; the level is the other printed digit, else 3 (376 of 376 against the dark box of the drawing). `SRRI` 93.6% (2,593 of 2,770) |
| OGC, with its date | 100% | `Ongoing_Charge_Recurrent` 94.0% within 0.05 pp, 98.3% within 0.20 pp |
| Management fee | 100% | new data (decision 1); audit pair with the KID's cost row |
| Performance fee | 41.7% print a value (the rest print `-`) | none |
| DB risk profile, complexity | 95.6% | none |
| AUM (fund, class, date) | 99.9% / 99.2% / 99.2% | none (new data); EN thousands separator is a comma |
| Volatility, fund and benchmark | 99.7% | P2 `vol_ann` rolling_3y: 73.4% within 2 pp, median gap 1.1 pp |
| Sharpe, fund and benchmark | 99.6% | not audited (decision 3) |
| Max drawdown, fund and benchmark | 99.7% | not audited (decision 3) |
| Correlation, beta, alpha, TE, IR | 98.9–99.7% | none (new data, decision 2). Beta is printed with a `%` sign but is a plain coefficient (median 0.52) |
| Top 10 holdings | 88.8% (all ten, total reconciles in 2,612) | none |
| Asset, geography, sector, credit, currency breakdowns | 93.5 / 93.5 / 92.4 / 91.1 / 93.5% | P1 Geography / Sector_Focus / Credit_Quality: Phase B, through `crossValidateFundAttribute` |

## Parse rules learned
- The chart labels repeat every percentage in decimal-comma form (`20,73%`); the table rows are the label line followed by a decimal-point percentage. Skip the comma lines.
- Breakdowns print at most ten rows: the geography rows sum to a median of 95.9% (1,270 documents below 95%); store what is shown, never normalise to 100.
- **Numeric labels:** the geography breakdown prints some countries as ISO 3166 numeric codes (`036` Australia, `076` Brazil, `056` Belgium, `040` Austria, `060` Bermuda; in 45% of
  documents); the credit breakdown prints `850`, `995`, `997` (in 2,037 / 1,396 / 1,256 documents) with no legend (open question 2). Maps belong in `classify_utils.py` (R-1, P#8).
- The risk digits may be fused (`Low 34 High`) or on their own line; the drawdown label may share its line with the value; the fund AUM line must not match `FUND MGMT. CO.`.
- **The header dates of the EN template are US order, MM/DD/YYYY** (inception, OGC and AUM dates): the first number is never above 12 in the 2,942 texts, the second is
  in 1,769 inception dates, and copies downloaded on 2026-12-01 print AUM dates 10/30/2026 and 11/09/2026. A DD/MM reading drops 60% of the inception dates and swaps
  day and month in the rest. DB prints `01/01/1901` where the inception date is unknown (48 documents): NULL, never a date (P#10; parser `fmdb_fields 2`).

## Open questions
1. What `850`, `995` and `997` mean in the credit breakdown (not-rated, cash, other?): stored as the raw label with `label` NULL until a document legend or DB's
   answer says (an equity fund prints `850` at 77.6%, so probably "not rated").
2. The 5.6% of documents without printed risk digits: the dark box of the drawing would give the level, but that needs a change of the extractor (the store keeps text
   only). Deferred; the KIID SRRI stays the risk value of P1.
3. The 11% without a top 10 and the 6.5% without breakdowns: absent by nature (funds of funds, money market) or a layout the parser misses. Not yet measured.
4. P1 Geography / Sector_Focus / Credit_Quality against the breakdowns: a later step through `crossValidateFundAttribute`, with an old-vs-new measurement first.

## Phase B (built 2026-12-03; commits 181adf3 parser, 27d9c7e storage and sync, then the audit and these documents)
- Parser `proyecto1/harvest/fmdb_fields.py` (pure; `PARSER_VERSION`), label map in `classify_utils.normalize_factsheet_label` (R-1). On the 2,942 stored texts in 1.3 s:
  2,942 profiles, 93,138 breakdown rows, 26,120 holdings; 0 constraint violations, 0 duplicate keys.
- Tables `silver.fund_factsheet_profile` (header, fees, AUM and the 3-year statistics: one row per document), `fund_factsheet_breakdown` (long), `fund_factsheet_holding`,
  keyed like the terms row and referencing it (`SCHEMA_REFERENCE.md` TABLA 8). Written by `p1_factsheet_sync.py` in the terms transaction, behind the same canary;
  an empty parse writes nothing, the profile by COALESCE, a section replaced only by a parse that read it. Absent tables: `NORM-020`.
- Audit pairs, one rule (`fmdb_fields.kid_pairs`) for the sync's `NORM-021` line and for `scripts/audit/p1/factsheet_fields_audit.py`. Measured on the stored texts
  (disagree / compared): currency 5 / 2,940 (0.2%), share type 88 / 2,621 (3.4%), horizon 65 / 1,412 (4.6%), OGC 50 / 2,923 (1.7%), risk level 177 / 2,770 (6.4%),
  pure fee above the KID cost row 18 / 2,844 (0.6%). Volatility against P2 `vol_ann` `rolling_3y` (2 pp): in the audit script only (P1 never reads P2).
- **Owner steps:** `python scripts/mig/fondos/migrate_factsheet_fields.py` (dry run), then `--apply`; the fill is `p1_factsheet_sync.py --reparse-stored` (seconds),
  after which every monthly sync keeps the tables current by itself.
- Refresh timing against DB's monthly publication: measured from the store's `as_of` once two monthly editions are stored.
