# Handoff: fund-system reliability, consolidated state of 2026-12-12 evening (FND-0325 S7 closed; decision 3 ruled; joint flip prepared for the owner)

Rewrite this page in place, never amend it. **This page is the single synchronization point** for three workstreams: FND-0489 D1 (Sharpe risk-free),
FND-0325 (`Asset_Currency`), and the share-class access analysis (FND-0475). `doc/backlog/HANDOFF_FND0325.md` stays the FND-0325 measurement record
(pre-registration, S3/S4/S6 numbers); where it and this page differ about order, decisions or state, **this page wins**. Its section 5 starter prompt is
superseded by section 8 here.

## 0. Corrections to earlier reports (verified 2026-12-08 19:00; last item 2026-12-12)
- **FND-0489 D1 is ON and deployed**, not pending: the owner's flip `2d492b4` (`SHARPE_RF_PERIOD_MEAN_ENABLED` True, `CALC_VERSION` `20261208`), full
  receipt PASS 9,498 at `2d492b4`, published. Owner-run `P2P3_runCycle --no-discover --force` 14:51-17:32, every step RC 0.
- **FND-0475 is CLOSED** (delivered with its switch OFF). The later decision to switch the filter on has no open owner ticket; it is recorded on FND-0475
  logs 3716-3717 and listed here (section 4).
- FND-0325 S6 full receipt: PASS 9,515 at `067072e`.
- **The newest DRAFT is `cartera_shock_energetico_202612_b20261208225059`** (built 12-08 22:51, after the 22:48 P2 run), not the D1 DRAFT `..._b20261208171806`
  (17:18) that earlier versions of this page named "newest". Both are DRAFT; S7 reports both (verified 2026-12-12 in `portfolio_scenarios`).

## 1. Status by workstream
| Workstream | Done | In progress / next | Waits on |
|---|---|---|---|
| **FND-0489** D1 Sharpe rf (IN_PROGRESS) | code `73397ea`; flip `2d492b4`; recompute + DRAFT `cartera_shock_energetico_202612_b20261208171806`; diff on FND-0489 log 3714, `AUDIT_B5_INTEGRITY_SWEEP.md` (`4f4da1d`); first affected scenario on FND-0438 log 3715 | nothing now | D2 (capture sign) and D3 (momentum basis) after R6, ruled; the ticket stays IN_PROGRESS until then |
| **FND-0471** B5 audit (IN_PROGRESS) | session 1 (`24249c1`): D1-D3 found; **session 2 DONE** (`4a51878` + `1b1064c`, log 3722): controls 1-4 **PASS 4/4**, every matrix cell has a verdict (`AUDIT_B5_INTEGRITY_SWEEP.md`); full receipt PASS 9,515 / 0 at `1b1064c` | nothing now; F10 (`regime_returns` flat 4 % rf, swallowed exceptions, no selection effect) stays on this ticket | D2, D3 after R6 |
| **FND-0490** manager-cap double count + no ISIN tie-break (**DEFERRED** to 2027-06-01 / R6 verdict) | found by B5 control 3: `build()` counts a manager twice across sub-portfolios (1 of 30 picks: Equilibrada LU0826453069 vs IE00BDZS0987); one score tie (Dinamica 1.0129) resolved by input order | frozen: FND-0438 freeze intact, zero exceptions | post-R6 gates (section 3 item 9) |
| **FND-0325** `Asset_Currency` (IN_PROGRESS, HIGH) | S1 `32f1139` (DDL applied), S2 `4f8503c`, S3 `17c537b`/`50f7db5`, S4 `3cd647f`, S5 `c08c1bb`, S6 `067072e`, **S7 `6813e65`** (class hedge token, OFF; 109 classes, the 25 fixed); three switches OFF; no live write. Numbers: `HANDOFF_FND0325.md` section 2, S7 | flip APPROVED (decision 3, FND-0325 log 3731); script ready: `out/audit/fnd0325_flip/RUNBOOK.md` (`apply_flip.py`, dry run checked: 18 replacements, 8 files); P2 fx family staled by the same switches (`7674d73`) | the owner runs the runbook (flip commit, receipt, P1, P2 fx, DRAFT, FX gate check) |
| **FND-0491** ES_UNHEDGED matches the investor compensation scheme sentence (DEFERRED, LOW) | opened 12-12 from S7 (13 funds, no exposure effect; 3 fixed by S7), link RELATED CONFIRMED to FND-0325 (893) | frozen | post-R6: 2027-06-01 / R6 verdict |
| **FND-0486** Development_Status EM (OPEN, LOW) | scope widened 12-07 (about 16 real defects among 27 Geography M1 divergences) | not started | FND-0325's closure-gate counts (done in S6) and the owner's order |
| **Class access** (FND-0475 CLOSED) | in-memory build OFF vs ON (log 3716): OFF = the 12-08 DRAFT 30/30; ON = 30 buyable funds, no cash, 13 change (Defensiva 6, Equilibrada 3, Dinamica 3, one Dinamica fund moves to Equilibrada). Owner chose Option A (log 3717) | nothing | the R6 verdict AND a full PIT ON-vs-OFF backtest comparison; then the owner's order |

## 2. Switches (verified in `shared/config.py`, 2026-12-08)
| Switch | State | Turns on when | Owner |
|---|---|---|---|
| `SHARPE_RF_PERIOD_MEAN_ENABLED` | **ON** (`2d492b4`) | done. Rollback = False AND another full recompute | FND-0489 |
| `P3_CLASS_ACCESS_ENABLED` | OFF | R6 verdict + full PIT ON-vs-OFF re-baseline, then the owner's order (Option A, FND-0475 log 3717). Do not propose it before then | owner |
| `CLASS_ACCESS_RESTRICTION_FILTER_ENABLED` | OFF | not planned (KID restriction recorded, never filtered) | - |
| `ASSET_CURRENCY_FACTSHEET_ENABLED` (S4) | OFF, **flip approved 12-12** | the owner's run of `out/audit/fnd0325_flip/RUNBOOK.md` (S2 + S4 + S7 together) | FND-0325 |
| `ASSET_CURRENCY_CLASS_TAIL_ENABLED` (S2) | OFF, **flip approved 12-12** | same runbook (alone it raises the unknown share to 59 %) | FND-0325 |
| `HEDGING_CLASS_TOKEN_ENABLED` (S7) | OFF, **flip approved 12-12** | same runbook (S4 without it counts the 25 EUR-hedged classes as exposed) | FND-0325 |
| `P3_FEE_AWARE_CLASS_ENABLED` | OFF | not planned; relevant to the class-access question (it picks among classes of a family by fees) | FND-0436 |
| `P3_DATA_HOLD_ENABLED` | ON; one hold: IE00008TZ2E8 (credit, FND-0402) until 2027-03-05 | - | FND-0402 |
| `FX_EXPOSURE_CONSTRAINT_ENABLED` | ON (budget `MAX_NON_EUR_UNHEDGED_WEIGHT` 0.30; HARD promotion gate, no relaxation: decision 3) | - | - |
| `MACRO_LEGS_*` | OFF permanently (FND-0479 REJECTED) | never without a new pre-registration | - |
| `PROMOTION_AUDIT_IDENTITY_GATE_ENABLED` | OFF (shadow) | - | - |

## 3. Cross-ticket interactions (read before starting any of them)
1. **D1 -> FND-0325:** done in S7: the replay reports PRODUCTION and both 12-08 DRAFTs (D1 `..._171806` and the newest `..._225059`), section 0.
2. **FND-0325 flip -> selection (R6):** `Asset_Currency` feeds `fx_exposure`, which is a construction constraint, so the flip can change the selection. It
   is a P1 attribute change (R-2: classifier, INTER rules, then a P1 pass the owner runs, then a DRAFT) inside the R6 window: it needs the same FND-0438
   freeze-exception entry as D1 (commit, version, first affected scenario).
3. **FND-0325 <-> class access:** the buyable classes that replace institutional ones are often hedged or non-EUR (IE00B51H7M53 Muzinich USD-hedged,
   IE00B7KFL990 PIMCO Income E USD, LU0683600562 AB Select A USD). Run the class-access PIT re-baseline AFTER the FND-0325 flip, or it has to be redone.
4. **FND-0325 <-> FND-0402, same fund IE00008TZ2E8 (Man Dynamic Income EURHDG):** a data hold for its credit quality (FND-0402) and a false GBP exposure
   from its NULL `Hedging_Policy` (S7 fixes it once ON: the replay drops the false GBP 5.5 % of PRODUCTION). The hold stays until FND-0402's verdict.
5. **FND-0325 S7 <-> FND-0483:** confirmed at S7: the name is a primary signal, no M2 write, no source column needed; `hedging_policy_source` stays FND-0483's
   open part (the trace tag `HEDGING_FROM_NAME_CLASS_TOKEN` names the rule in `Inference_Trace`).
6. **FND-0471 B5 session 2 <-> class access:** control 2 (P2 vs P3 eligibility) must treat the class-access filter as a documented boundary while it is OFF in
   both engines.
7. **FND-0471 <-> FND-0489:** defects that B5 finds go to new tickets or, if they are metric-basis defects, onto FND-0489; a HIGH defect pauses before frozen
   R6 code unless the owner authorises (as for D1).
8. **R6 (FND-0438):** every selection input changed inside the window gets a log line (D1: 3715). D5 (criteria to stop or redesign the model) is due by
   2026-12-31, before any R6 result is read.
9. **Post-R6 batch FND-0490 + FND-0444 (family key), owner order 2026-12-12 (FND-0490 log 3724, links 889-891):** (a) ONE atomic deployment (link
   `RELEASE_WITH`), never FND-0490 alone: the double count is an accidental extra barrier, across sub-portfolios only, against same-manager duplicate classes
   the incomplete family key does not group (inside one sub-portfolio a manager can already hold 2; duplicates are blocked today by the twin rule and the
   family exclusion). (b) Before any code (June 2027): a joint transversal audit (`funcional-audit` + `functional-gap-analysis`) over FND-0444, FND-0490,
   FND-0489, FND-0470, mapping shared assumptions: FND-0470 zero-imputation score ties vs the FND-0490 ISIN tie-break, FND-0489 parity boundaries.
   (c) End-to-end portfolio invariant tests: zero duplicate underlying funds across ISINs, the real manager concentration limit. (b) and (c) are `manual`
   close conditions 255-257 on FND-0490 / FND-0444.
10. **FND-0325 flip -> P2 fx family (found 12-12):** P2's cache key never reads `fund_master` and P2 aborts when no NAV is new, so a P1 change of `Asset_Currency` /
    `Hedging_Policy` leaves `fx_contribution_ann` (the scorer's x0.80 fx rule, the P3 `fx_view_canary` gate) on the old attributes. `7674d73` makes the three switches
    P2 bundle flags of the fx family; the runbook still forces the fx recompute (`P2_calculateIndicators.bat --force --metrics fx`) because of the no-new-NAV abort.
11. **R6 freeze exception (FND-0438 log 3735, 12-12):** the joint activation S2 + S4 + S7 is approved as a classification / FX metadata fix; the first scenario built
    under it is to be named on FND-0438 after the owner's DRAFT (runbook step 9).

## 4. Owner decisions (decided 2026-12-08 evening; FND-0325 and FND-0438 logs)
| # | Decision | Ruling |
|---|---|---|
| 1 | Next FND-0325 step | **S7 APPROVED**, before FND-0486 (hard precondition of the switch flip) |
| 2 | Session order | **B5 session 2 first**, then S7 (independent) |
| 3 | FX budget (cap 30 %) | **RULED 12-12 (FND-0325 log 3731):** the 30.0 % cap stays a HARD promotion gate, no relaxation; hidden FX risk (S2 + S4 + S7: PRODUCTION 33.5 %, 12-08 DRAFTs 39.0 % USD) is resolved before any promotion. Joint flip S2 + S4 + S7 approved; FND-0438 freeze exception log 3735 |
| 4 | Promotion of the 12-08 DRAFT | **NOT promoted** for new Defensiva capital (6 of 10 Defensiva funds not buyable at DB) |
| 5 | D5 stop / redesign criteria | **define and commit by 2026-12-31**, strictly before any R6 result is read. Still open: D6 dead-fund source (FND-0436) |
| 6 | Sleep test; FND-0488 (plug in disk D:, run 'Fondos PG offbox copy' and 'Fondos PG backup (rotating)' once; last off-box copy 11-28) | **owner to do** (one-off, manual) |

Ruled, do not reopen: persistence from 84 months in both engines; a missing metric scores 0; month-end timing (B3); sleep, not shutdown, from day 25 to day 4;
class-access filter OFF until R6 + PIT re-baseline (12-08); D2 and D3 after R6 (12-08).

## 5. Execution plan (one package per session)
| # | Session | Done when |
|---|---|---|
| 1 | ~~B5 session 2~~ **DONE 12-12** (`4a51878`, `1b1064c`): 4/4 controls PASS; defect FND-0490 deferred post-R6 (section 3 item 9) | done |
| 2 | ~~FND-0325 S7~~ **DONE 12-12** (`6813e65`, switch OFF): 109 class-token moves, the 25 fixed; replay on PRODUCTION and both 12-08 DRAFTs | owner reads the budget (decision 3) |
| 3 | **FND-0325 flip, APPROVED 12-12, owner-run:** `out/audit/fnd0325_flip/RUNBOOK.md` (flip commit, receipt, P1, P2 fx, DRAFT, FX gate <= 30.0 %); freeze-exception line done (log 3735) | new DRAFT within 30 %, its id on FND-0438, DRAFT diff recorded |
| 4 | FND-0486, then B6, B7 (plan calendar) | see the plan |
| post-R6 | FND-0490 + FND-0444 batch behind its audit and invariant-test gates (section 3 item 9); D2, D3 (FND-0489); class-access PIT ON-vs-OFF re-baseline and the flip decision; the four FND-0456/0458/0459 follow-ups and tickets linked to FND-0438; delete legacy `Backtester.run()` | - |

**B5 session 2 controls (owner, 2026-12-08; all PASS 12-12, evidence `out/audit/b5/`, kept for reference):**
1. **Look-ahead (strict PIT):** macro inputs filtered by publication date, not period end; flash values overwritten in place (vintage exposure measured, a
   conservative lag floor if no vintages); forward-fill with an explicit staleness cap, never interpolated; rolling / expanding macro regressions use only
   observations <= t - lag, no full-sample centring; young-fund fallback uses pre-cutoff data only; EUR conversion by share-class currency, hedged classes not
   converted twice, holiday carry-forward backward only; non-EUR crosses scanned for 0 / NULL / holiday spikes; retired funds eligible before retirement only.
   **Gate:** extend the 2019-12 / 2024-06 truncation test through FX-adjusted NAVs, macro features, betas, composite scores and the final selections and
   weights: any diff > 1e-15 fails. A leak is fixed in a shared causal helper with a cut-off-invariance test and a before / after count per sub-portfolio.
2. **P2 vs P3 consistency:** diff the two engines on rf and Sharpe / Sortino windows (post-D1; `regime_returns` still uses the flat 4 %), eligibility filters
   (nature, class, investor type, minimum investment, young funds), FX source and missing data, macro lags / lookbacks / shrinkage, winsorisation, NULL
   handling, normalisation. **Gate:** both engines on 2019-12, 2024-06 and the latest date over one universe: eligible sets, sub-metrics and composite scores
   agree to 1e-12 (1e-15 where deterministic), or the difference is unified or documented as a boundary (class access: section 3 item 6).
3. **The Equilibrada replica gap** (measured again 12-08: the replica predicted 9 of 10 kept, the DRAFT kept 7): builder and the session-1 simulator on the
   newest DRAFT's inputs, dumping stage A (eligible set), B (sub-metrics and composite per ISIN), C (tie-break order: an explicit deterministic tie-breaker
   such as ISIN ASC), D (constraints). **Gate:** name the diverging ISINs, the stage and the root cause; patch the inconsistent rule; 10/10 in all three
   sub-portfolios (Dinamica's gap is the duplicate-twin rule the replica lacks: part of this gate). The real builder can run in memory
   (`out/audit/fnd0489_flip/class_access_portfolio_diff.py`: `candidates=` + `dry_run=True`, read-only session) and reproduced the DRAFT 30/30.
4. **Closure:** remaining report sheets match `gold` (FX denominators, no stale cache); a new HIGH defect: classify its effect on the three sub-portfolios,
   ticket it, and pause before touching frozen R6 code unless authorised; ONE full receipt; update the audit record and this page.

## 6. State (verify before relying on it)
| Item | State |
|---|---|
| Git | code baseline (frozen for R6) `1b1064c` (full receipt PASS 9,515 / 0); S7 `6813e65` + `7674d73` (P2 fx flags) add OFF switches only, no selection code; S7 receipt PASS 9,546 / 0 at `7ea1511` (FND-0325 log 3730); untracked `SKILL.md` and modified `.claude/settings.local.json` belong to other sessions: never touch |
| PRODUCTION / DRAFTs | `cartera_shock_energetico_202611_b20261115113822` / D1 DRAFT `..._202612_b20261208171806` (not promoted; 11 of 30 not buyable at DB); newest DRAFT `..._202612_b20261208225059` (22:51, section 0) |
| Stored metrics | 3,709 funds on `20261208` (P2 run 12-08 14:56-17:17, RC 0); POST audit `post_20261208_171959_p2` OK |
| Backtest | the 12-08 report's `3_Backtesting` passed its four gates (263 months, data end 2026-11-30) |
| Autopilot | SHADOW (moves nothing) |
| Backlog | 55 not closed (12-12); re-read with the preflight |
| Monthly tasks | both have WakeToRun; next refresh window opens 12-25; next draft from 2027-01-01 (waits on days 1-3 for month-end prices, builds on day 4) |

Owner items carried from 12-04 (unverified, no ticket): did the 12-04 "Fondos TEST" message box appear; the 12-04 cycle's gap 14:43-16:29 (report written,
no work logged); 12-04 telemetry `STEP_SLOW` (P2_DISCOVER 5371 s, P2_CALC 7425 s).

## 7. Dated items, facts, pitfalls
| When | Item |
|---|---|
| 12-25 | monthly NAV refresh window opens; FND-0448 closes on its first OK row |
| 12-31 | D5; FND-0389 returns |
| 2027-01-01..04 | first live test of the month-end wait (01-01 is a holiday) |
| 2027-01-15 | FND-0413 with 0281 and 0282; FND-0385 returns |
| 2027-03-01 | FND-0487 returns |
| 2027-03-05 | IE00008TZ2E8 data hold lapses (FND-0402) |
| about 2027-05 | R6 verdict releases the tickets linked to FND-0438 |
| 2027-06-01 | FND-0490 returns (with FND-0444): transversal audit first, then code; FND-0491 returns |
| 2027-05-31 | FND-0421, 0418, 0424 |

Facts not to re-derive: portfolio vs costed eligible pool, 84-month floor, 25 bp: Sharpe 0.647 vs 0.620, max drawdown -11.34 % vs -14.51 % (log 3260); the
12-08 report: Sharpe 0.65 vs 0.62, realised IPC+M3 beaten in 34 % of 12-month windows. Source publishes the month-end NAV within one business day. PIT report
about 515-615 s cold. Full receipt about 10 min. Access rule: DB's printed minimum above `CLASS_ACCESS_MIN_CAP` (10,000, the class's own currency); per-class
reasons: `out/audit/fnd0489_flip/access_reasons.py`. The scorer keeps one class per family per sub-portfolio (best score), so a retail class never appears
while the filter is OFF.

Pitfalls: files with a date in the name are silently git-ignored (`*_2026[0-9]*`); a script that writes to the backlog must `import shared.config` first (it
loads `.env`); the classifier refuses an agent's switch flip: prepare a script and a commit message, the owner runs and commits (D1: `out/audit/fnd0489_flip/`);
`close_release` only after the commit is on `origin/master`, with `set FONDOS_ACTOR=human:<login>` and a `tests_pass` condition naming the full sha;
a `Refs:` trailer moves an OPEN ticket to IN_PROGRESS and reopens a closed one (never cite FND-0475); report gate codes `BT_PIT_ENGINE`,
`BT_REGIME_COVERAGE`, `BT_SAMPLE_PARITY`, `BT_TARGET`; inline Python with quotes breaks in PowerShell, bash heredocs halve backslashes.

Rules: preflight first (`python scripts/gov/repo/preflight_check.py`), WSL keepalive before database work, interpreter
`C:\Users\jacor\.conda\envs\des\python.exe`; read a ticket's description and logs, then `backlog_links.py --for FND-nnnn`, before working it; every backlog
write sets `FONDOS_ACTOR=agent:<model>`; collision pairs: decide them yourself; no live write, switch flip, study or promotion without the owner's order;
agents never start launcher `.bat` files or `-Register` tasks: give the owner the `cmd` line; the scheduled tasks run the working tree (09:00 draft, 20:00
refresh): leave no half-edited file then; not to be read (protects R6): turnover, cost or selection-difference fields of the forward shadows. Replies: English,
ultra-short, decision first.

## 8. Starter prompt
```
Read doc/backlog/HANDOFF_FUND_RELIABILITY.md (the single synchronization point; doc/backlog/HANDOFF_FND0325.md is only the FND-0325 measurement record).
Run the preflight first, leave SKILL.md and .claude/settings.local.json alone, start the WSL keepalive before database work.
First tell me: whether master is published, whether I ran out/audit/fnd0325_flip/RUNBOOK.md (flip commit on master, receipt, P1/P2/DRAFT logs), and the new DRAFT's FX line.
This session: if the runbook ran, record the first scenario under the FND-0438 freeze exception and the DRAFT diff (read-only), then FND-0486 only on my order;
if not, nothing on FND-0325.
Code baseline 1b1064c is frozen for R6 (FND-0438): no selection-code change; FND-0490 / FND-0491 stay deferred. D5 due 2026-12-31. The 30 % FX cap is a HARD gate.
Do not read the shadow comparison fields. No live write, switch flip, study or promotion without my order.
Stop after that package and report. Replies in English, ultra-short, decision first.
```
