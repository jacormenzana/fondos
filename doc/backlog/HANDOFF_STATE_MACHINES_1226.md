# HANDOFF - PKG_STATE_MACHINES: the 12-26 checks

Written 2026-12-19 23:45 from verified state. For the agent session that runs on **Saturday 2026-12-26**. The canonical record is
`doc/backlog/PKG_STATE_MACHINES.md` (decisions D-T, D-BASE, D-W, D-R, D-G, D-FND-0513; facts F1-F19). Read it first. This page only lists the steps.

## 0. Before anything
- Run `C:\Users\jacor\.conda\envs\des\python.exe scripts/gov/repo/preflight_check.py`. Expected dirty files: `.claude/settings.local.json` (modified) and `SKILL.md` (untracked). They are not yours: never touch them.
- Hold WSL open before any Postgres or `/pitr` read: `wsl -d Ubuntu -- bash -c "sleep infinity"` in the background.
- Backlog writes: `FONDOS_ACTOR=agent:claude-opus-5-5`, and `import shared.config` first (it loads the agent DSN; `load_dotenv` alone is refused as a live write).
- Run WSL scripts from a file in the session scratchpad: `MSYS_NO_PATHCONV=1 wsl -d Ubuntu -u root -- bash /mnt/c/<scratchpad>/x.sh`. Inline `bash -c '...'` breaks the quoting.

## 1. Boundaries (the freeze lasts until the 12-26/27 weekend is over)
- **Allowed on 12-26:** read-only checks; log-only notes; the FND-0510 condition swap (step 2); opening the A-Leverage ticket once FND-0510 is CLOSED (step 3).
- **Not allowed:** any edit outside `doc/`; any write, delete or move in `/pitr` (no manual base: D-BASE); scheduled-task changes; watcher restarts; status transitions by the agent; clones or worktrees; turning the autopilot off (it stays ON).
- **Not on 12-26:** withdrawing the 2 module proposals on FND-0511 (module events 1122 `preflight_check.py` and 1123 `p1p2_monthly_refresh.py`; keep 1121 `owner_deploy.py`). Approved by the owner, to do when work resumes on 12-28.
- Ticket states to leave as they are: FND-0448 READY_FOR_DEPLOY (the autopilot may close it on its own), FND-0511 OPEN, FND-0512 DEFERRED (review 2027-01-04), FND-0513 OPEN.

## 2. FND-0510 - from 18:04 (its 7 days in ON: 2026-12-19 18:04 → 2026-12-26 18:04)
Closing rule: 7 days in ON with **0 reopens and 0 P2-type divergences**. Then the owner closes it (manual condition 281: no probe can pass it).

1. **Mode:** `python scripts/gov/backlog/autopilot_mode.py` (read-only, no `--set`). Expected: ON, last mode event = 5 (system:autopilot, ON, 2026-12-19 18:04:18). Any later mode event (a demotion, OFF, SHADOW) is a finding: report it.
2. **Reopens in the window:** `SELECT reopen_id, action_point_id, kind, actor, cause, event_ts FROM backlog.reopen_event WHERE event_ts >= '2026-12-19 18:04:18+01'`. Expected 0 rows.
3. **Autopilot actions and their reversals:** `SELECT event_id, action_point_id, from_status, to_status, event_ts FROM backlog.status_event WHERE actor = 'system:autopilot' AND event_ts >= '2026-12-19 18:04:18+01' ORDER BY event_ts`. For each one, look for a later `status_event` by a `human:*` actor on the same ticket that moves it back. A reversal, or a reopen of an autopilot closure, counts as a divergence. Known before the window: CLOSE FND-0447 and UNDEFER FND-0411 at 18:25 (both inside the window; neither had been reversed on 12-19 23:30).
4. **If steps 1-3 are clean**, swap the test condition (agent write, allowed). Retire condition **277** (`tests_pass []`). Add `tests_pass ["603fdaa6b6ce96dbb3633728a27f3405c28c31ff"]`, with the reason "A-Core delivered in 603fdaa (Refs:-only ticket, no delivering commit); package page P3". Use `bc.retire_close_condition(277, reason, actor=A)` and `bc.add_close_condition("FND-0510", "tests_pass", [sha], reason, actor=A)`. First check the receipt: `python scripts/gov/delivery/delivery_attest.py --verify 603fdaa6b6ce96dbb3633728a27f3405c28c31ff` (the full 40-character sha; exit 0 = intact passing receipt) (full receipt PASS, 10034 passed on 12-19).
5. **Gate:** `bc.gate_blockers("FND-0510", "CLOSED", delivery=True)`. Report the exact list; the manual condition is expected to remain the owner's. Run `close_release.py --help` again before giving the owner any line (standing rule).
6. **Hand the owner his close** (cmd.exe; his console reads the human login from the vault by itself; dry run first, then the same line with `--apply`):
   ```
   set FONDOS_ACTOR=human:jacor
   C:\Users\jacor\.conda\envs\des\python.exe scripts\gov\backlog\close_release.py --release R2026.12-STATE-A1 --tickets FND-0510 --solution CODE_FIX --log "A-Core 603fdaa: 7 days in ON 2026-12-19 18:04 to 12-26 18:04, 0 reopens, 0 divergences; full receipt PASS"
   ```
   If the dry run refuses the release label, propose another; never invent its fields.
7. **If step 1, 2 or 3 is not clean:** no swap. Log the finding on FND-0510 (log only) and report it. FND-0510 stays IN_PROGRESS; the owner decides.

## 3. A-Leverage - only after FND-0510 is CLOSED (decision D-T)
1. `python scripts/gov/backlog/backlog_links.py --new "A-Leverage (A3 then A4): a closure reuses a passing receipt on an earlier code commit that cites the ticket (shared/delivery_receipt.reusable_receipt; backlog_autopilot._receipt_blockers; close_release.receipt_scope_gate); preflight and commit-msg notes for cited tickets whose conditions pass without Closes: or that have NO_PROBES"`. Precheck on 12-19: nothing close (top score 0.06). Read the logs of anything new that ranks high before opening.
2. `bc.open_ticket(...)` with these fields:
   - `title="A-Leverage (A3 then A4): reuse a code commit's receipt for a documents-only Closes:, and notices for tickets ready without Closes:"`
   - `nature="CHG"`, `object_type="N/A"`, `object_name="shared/delivery_receipt.py::reusable_receipt"`, `priority="MEDIUM"`
   - `session_id="FND_20261226_DEV_STATE_MACHINES"`
   - `description` = the approved P4 designs (package page P4 row)
   - `first_log` = "Opened by owner decision D-T (2026-12-19) after FND-0510 closed; one full receipt on the A4 commit (D-R 4); code from 12-28 in the order of D-W."
3. Add its closing condition: `bc.add_close_condition(id, "tests_pass", [], "the A4 commit's full receipt (D-R 4); the sha is pinned at delivery", actor=A)`.
4. If FND-0510 is not CLOSED by the end of the session, do not open it. Say so in the report.

## 4. Base backup - after 22:48 CET (decision D-BASE, option (a))
The window has 9 starts, 14:48 → 22:48, end included (F19). The check is final once the 22:48 start has finished (about 23:00; the task limit puts the worst case at 01:48 on 12-27).

**PowerShell, one line per start** (rc 0 = not due or base OK; 75 = deferred by the cycle guard):
```
$s=[datetime]'2026-12-26 14:00'; $xp="*[System[TimeCreated[@SystemTime>='"+$s.ToUniversalTime().ToString('s')+"Z']]] and *[EventData[Data[@Name='TaskName']='\Fondos PG basebackup+prune']]"; Get-WinEvent -LogName Microsoft-Windows-TaskScheduler/Operational -FilterXPath $xp | ? Id -eq 201 | sort TimeCreated | % { "{0:dd HH:mm:ss} rc={1}" -f $_.TimeCreated,$_.Properties[3].Value }
Get-ScheduledTask -TaskName 'Fondos PG basebackup+prune' | Get-ScheduledTaskInfo | fl LastRunTime,LastTaskResult,NextRunTime
```
A start with no 201 line did not fire: check the System log for hibernation, as on 12-19 (Kernel-Power 42 / Kernel-Boot 27).

**WSL as root (script file in the scratchpad):**
```
P=/opt/docker/db/postgresql17/pitr
ls -la $P/base/                                   # markers are SIBLING files: <name>.complete, not inside the folder
ls $P/wal | grep -v '\.' | sort | sed -n '1p;$p'; ls $P/wal | grep -vc '\.'
prev=; g=0; for f in $(ls $P/wal | grep -v '\.' | sort); do n=$(( 0x${f:8:8} * 256 + 0x${f:16:8} )); [ -n "$prev" ] && [ $n -ne $((prev+1)) ] && { echo "gap before $f"; g=$((g+1)); }; prev=$n; done; echo gaps=$g
grep -h "START WAL" $P/base/*/backup_label
docker exec fondos_postgres psql -U fondos_owner -d fondos -At -c "select failed_count,last_archived_wal,last_archived_time,pg_walfile_name(pg_current_wal_lsn()) from pg_stat_archiver"
ps -eo pid,etime,cmd | grep -E "pg_basebackup|setup_wal_archive" | grep -v grep || echo none
df -h $P | tail -1
```

| Outcome | What it means | What to do |
|---|---|---|
| A new `20261226_*` folder with its `.complete` marker; prune kept the newest 2 (20261219_224803 + the new one), 20261216_215350 gone | normal | report; M-B1 met |
| Every start rc 75 (the 12-25 cycle held the lock) | deferred | option (a): 20261219_224803 stays the newest until 01-02 (at most 14 days). **No manual base.** Report it |
| Any rc other than 0/75, a new folder without a marker, a `.FAILED` folder, a WAL gap, `failed_count` > 0, or a backup process still running after 01:48 | finding | report it with the evidence; touch nothing in `/pitr` |
| `20261027_211745` or `20261105_183746` changed or gone | unexpected (they are deleted only by D3b, in the week of 12-28) | report it at once |

On 12-19 23:11 the state was: complete bases 20261216_215350 + 20261219_224803; WAL `000000010000005A00000069` → `000000010000005B0000008F`, 295 files, no gap; `failed_count` 0; 821 GB free.

## 5. Also read on 12-26 (read-only, context for the report)
- The 12-25 monthly refresh: `ingestion_log` rows of step `P1P2_MONTHLY_REFRESH` since 12-25, and FND-0448's state. Its closing condition 169 needs one OK row. If the row is OK, the autopilot closes FND-0448 on its next run.
- The autopilot hook log `out/audit/backlog_autopilot_hook.log`: last 10 lines, any unexpected action since 12-19.

## 6. Report (ultra-short, English, decision first)
1. What the owner must do now: the FND-0510 close line (or why not), and anything found in `/pitr`.
2. FND-0510: mode, reopens, divergences, condition swap (retired and added ids), gate blockers.
3. A-Leverage: the ticket id, or "not opened: FND-0510 still IN_PROGRESS".
4. Base backup: the outcome row from the table above, with the evidence lines.
5. 12-25 refresh / FND-0448 state.
6. Verbatim `git status`.

Update the memory entry `project_state_machines_pkg_20261219.md` with the results. The next stop is the week of 12-28: withdraw the 2 module proposals, then FND-0513 → B-Minimal (+D3b) → P5 → A3 → A4, with 4 full receipts and the 12-31 cutoff for the first two (D-W, D-R, D-G).
