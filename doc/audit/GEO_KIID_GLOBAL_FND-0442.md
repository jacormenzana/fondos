# GEO_KIID_GLOBAL — FND-0442 part (3): decision record

One page, rewritten in place (working method, outcome packages). Specification: `doc/decisiones/PREREG_FND-0442.md` (never edited for results).

## State (2026-12-06)

| Phase | State |
|---|---|
| 0 — Q0 parser accuracy | **PASS** (below) |
| 0 — vocabulary / country map, consumer re-test, exit-metric baseline | pending |
| 1 — `shared/factsheet_evidence/` + Credit port | not started (own ticket first; FND-0442 DEPENDS_ON it) |
| 2 — Geography pilot (2a guard, 2b tier) | not started |

## Q0 — DB factsheet geography parser vs the PDF

- Sample: 30 sealed editions (`doc/audit/factsheet_parser_check/geography_sample.csv`, commit 0d59051), drawn before any PDF was opened.
- Read blind (parsed rows not displayed), every printed row recorded in `geography_read.csv`; all 30 PDFs on disk are the stored version (SHA-256).
- **Result: 261 of 261 rows agree (100 %, one-sided 95 % Wilson lower 99.0 %); 30 of 30 editions fully right. Gate (≥ 98 %, ≥ 27 comparable): PASS.** Branch 2b stays open.

Findings for the tier design (the parser is faithful; these are properties of what DB prints):

1. **ISO-3166 numeric codes as labels:** `036` Australia, `040` Austria, `056` Belgium, `060` Bermuda, `076` Brazil (seen in 15 of 30 editions). The country map must translate them, or their weight counts as unmapped.
2. **Domicile, not exposure, on funds of funds:** LU2132880910 (Ireland 84.0 + Luxembourg 16.0), LU2132883187 (Ireland 69.5 + Luxembourg 26.0), LU0119196938 (Luxembourg 92.8), LU1191877965 (Luxembourg 99.8); LU0148742835 partly (Luxembourg 28.2). The tier needs a domicile guard: an edition dominated by fund domiciles (IE / LU) is unusable as exposure evidence.
3. **Top-10 cap:** 23 of 30 editions print 10 rows; printed totals are below 100 %. Shares are taken on the total printed weight (PREREG §6).
4. **Zero and negative weights** (`0.00`, `-0.00`, `-0.07`): valid rows; the tier ignores weights ≤ 0.
5. **Non-country labels:** `Other`, `Not available`, `European Union` — unmapped weight except `European Union` (Europe).

## Cost log

| Phase | Documents read | Sessions | Defects found |
|---|---|---|---|
| 0 — Q0 | 30 factsheet PDFs | 1 (shared with FND-0481) | 0 parser defects; 2 design inputs (ISO codes, domicile guard) |
