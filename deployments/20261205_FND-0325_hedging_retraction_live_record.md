# FND-0325 Hedging_Policy retraction: live record, 2026-12-05

Owner order (2026-12-05, pasted action points): turn `HEDGING_RETRACTION_ENABLED` ON, run a P1 pass limited to the 56 replayed ISINs with a snapshot before and a diff
after, rather than wait for the monthly cycle; accept the 7 retractions without a document signal, rule unchanged.

| Step | Evidence |
|---|---|
| Code | `05451c1` (fix behind the switch), `aedef39` (test fix; receipt PASS full 8,973 / 0), `404aad0` (switch ON + FIX-HEDGE-4 test updated to the guard) |
| Suite with switch ON (working tree, before the commit) | all green except one failure caused by a git-ignored local file (`scripts/audit/stat/run_statistical_audit_20261129.py`, 11-27) that only a working-tree run sees; unrelated |
| Replay (read-only) | `scripts/audit/p1/hedging_policy_replay.py`: 56 moves (53 retractions: 32 -> Unhedged, 21 -> NULL; 3 name-marker additions), list `out/audit/fnd0325_hedge/replay/moves.csv` |
| Snapshot before | every `fund_master` column of the 56 rows, read-only: `out/audit/fnd0325_hedge/live/before.json` |
| P1 pass | `proyecto1/run_block.py --nature-first --master-db --list-isin <56>`, RC 0, 56 records published, no ERROR |
| Diff after | `out/audit/fnd0325_hedge/live/diff.txt`: columns changed: `hedging_policy` 56, `updated_at` 56, `inference_trace` 8 (the Hedging trace tags only); **stored == replay for 56 of 56**; no `kiid_status` change |
| Universe after | active stored Hedged 544 -> 494, Unhedged 2,032 -> 2,062, NULL 366 -> 386 (= -53 +3, +32 -2, +21 -1); `BL66_HP_RETRACT` log rows 53 |
| Drift check after | `p1p2_cycle_report.collect_hedging_unsupported`: 0 of 494 stored Hedged without a signal (1 kept by the fail-safe) |
| Exposure KPI | PRODUCTION and newest DRAFT unchanged: 30.0 % non-EUR (USD 24.5 %, GBP 5.5 %); unknown 54.5 % / 55.5 % |

Rollback: none needed. The switch going back to False stops future retractions; the values already written stay (they are what a new fund with the same evidence gets).
Next package (owner order): `Asset_Currency` from the DB factsheet currency breakdown, `doc/backlog/HANDOFF_FND0325.md`.
