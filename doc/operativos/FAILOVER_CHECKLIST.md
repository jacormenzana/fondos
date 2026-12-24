# Failover checklist: run the fund system on another machine from the copy on E:

Batch 0b item 7 (owner order 2026-12-15). The external disk is E: since 2026-12-24 (D: before). A copy of this page, the comparison script and
the baseline run are stored next to the backups, in `E:\desarrollo\fondos\db\backups\pg_fondos\failover\`. Steps 2-4 were tried on 2026-12-15 in the cold restore
test of batch 0b item 6 (scripts and output in `out/audit/backlog_tiers_20261214/batch0b/`, result on FND-0438): a fresh dump restored into an empty
`postgres:17` with the two settings below gave the PIT backtest (no cache, 263 month-ends 2005-01 to 2026-11) **bit for bit** the same inputs, scores, weights
and table as the live database, with and without the attribute overlay.

**When:** this PC is lost or will not start, and the monthly DRAFT or a report is needed. **Not** `pg-server` (port 5432): it runs on this same PC and is
PostgreSQL 15.

## What you need

| Item | Where it is |
|---|---|
| A machine with Docker (Linux, or Windows with WSL2) and about 60 GB free | |
| The external disk E: | dumps in `E:\desarrollo\fondos\db\backups\pg_fondos\dump\` (`globals_<STAMP>.sql`, `fondos_<STAMP>.dump`, `gestion_<STAMP>.dump`); point-in-time set in `...\pg_fondos\pitr\`; this page and its files in `...\pg_fondos\failover\`. On another machine the disk may get another letter |
| The code at the sealed commit | `git clone https://github.com/jacormenzana/fondos.git`, then `git checkout <HEAD logged on FND-0438 as the pre-12-25 baseline>` |
| The Python environment | `environment.yml` (Windows) or `environment-linux.yml` from the clone: `conda env create -p <path>\des -f environment.yml` |
| The `.env` file (git-ignored) | your own copy. The owner vault does not move: it is tied to this Windows user (DPAPI) |

## Steps

1. **Pick the newest dump set** on E: (the newest `<STAMP>` that has all three files). Its copy was SHA-256-checked when it was written
   (`C:\data\backups\offbox_copy.log`, line `OFFBOX BACKUP OK`).
2. **Start an EMPTY PostgreSQL 17 with the live settings.** Not `docker compose`: it loads the DDL of `db/pg/` into a new data folder, and the restore
   would then fail on tables that already exist. Use:
   `docker run -d --name fondos_postgres -p 127.0.0.1:5436:5432 -e POSTGRES_USER=fondos_owner -e POSTGRES_PASSWORD=<temporary> postgres:17 -c timezone=Europe/Madrid -c "datestyle=iso, mdy"`
   (the two settings of `docker/postgresql.conf` that change what a query returns). The timezone matters: the restore test compares results to the bit.
3. **Roles:** `psql -U fondos_owner -d postgres -f globals_<STAMP>.sql`. One error, "role fondos_owner already exists", is expected. The roles keep their
   passwords, so the DSNs in your `.env` work as before.
4. **Databases:** `createdb fondos`, `createdb gestion`, then `pg_restore -U fondos_owner -d fondos -j 3 fondos_<STAMP>.dump` (about 15 minutes on this
   PC, about 116 million rows) and the same for `gestion` (seconds). Both must end with rc 0 and no `error:` line. Then `ANALYZE`.
   If the globals put back a password you do not know, reset it from inside the container: `docker exec <name> psql -U fondos_owner -d postgres -c "ALTER ROLE fondos_owner PASSWORD '...'"`.
5. **Point the code at it:** in `.env`, `FONDOS_PG_DSN` / `FONDOS_PG_DSN_OWNER` / `FONDOS_BACKLOG_PG_DSN` with host `127.0.0.1` and port `5436`.
6. **Check before use:** `python scripts/gov/repo/preflight_check.py` (database reachable, no cycle lock). To prove the copy, run the PIT backtest
   (`scripts/launch/p3_pit_backtest.py --no-cache`, the arguments of the latest baseline's `manifest.json`) and compare its saved files by SHA-256 with that
   baseline with `restore6_compare.py` (stored with this page on E:; `out/` is not in git): every file must be EQUAL. The baseline run folder
   (`out/reports/pit_backtest/jan2027_baseline`) is stored there too, as `jan2027_baseline`.
7. **Use:** the DRAFT (`scripts\launch\P3_monthlyDraft.bat`) and the reports read only the database and the code. Do not run the P1/P2 cycle until
   the NAV sources and API keys of `.env` are in place.

## Limits

- The dump is as old as its `<STAMP>`: data written after it is lost unless the point-in-time set on E: is replayed (`scripts/mnt/backup/pitr_cycle.sh`).
- The Windows scheduled tasks (backups, monthly tasks) are not on the new machine: register them again (`scripts/mnt/sched/`), or run by hand.
