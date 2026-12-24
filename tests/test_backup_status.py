# -*- coding: utf-8 -*-
"""FND-0488: shared/backup_status.py, the check that the newest VERIFIED copy of the live database on the external disk is at most 8 days old. Pure
and file-based: no database, no WSL, no real log (every test writes its own logs in a temporary folder)."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shared import backup_status as bs  # noqa: E402

OFFBOX_OK = "=== [2026-12-14 21:35:15] OFFBOX BACKUP OK"
ROTATING_EXTERNAL = "[2026-12-14 21:10:27] external sets: 20261214_2107 20261128_1231 "


def _logs(folder: Path, offbox: str = "", rotating: str = "") -> Path:
    (folder / "offbox_copy.log").write_text(offbox, encoding="utf-8")
    (folder / "backup_rotating.log").write_text(rotating, encoding="utf-8")
    return folder


def test_only_the_lines_written_after_a_verified_copy_count():
    texts = ["[2026-12-12 14:54:01] FATAL: D: cannot be mounted - is the external disk plugged in?\n"
             "=== [2026-11-28 14:55:28] OFFBOX BACKUP OK\n",
             "[2026-12-12 15:22:03] WARN: external copy not made: D: cannot be mounted\n[2026-12-12 15:22:03] local   sets: 20261212_1520\nRESULT: LOCAL_ONLY\n"]
    assert bs.newest_verified(texts) == datetime(2026, 11, 28, 14, 55, 28)
    assert bs.newest_verified(texts + [ROTATING_EXTERNAL + "\r\n"]) == datetime(2026, 12, 14, 21, 10, 27)      # CRLF tolerated, newest wins
    assert bs.newest_verified([OFFBOX_OK, ROTATING_EXTERNAL]) == datetime(2026, 12, 14, 21, 35, 15)
    assert bs.newest_verified(["", "RESULT: OK"]) is None


def test_a_fresh_copy_says_nothing(tmp_path):
    _logs(tmp_path, OFFBOX_OK, ROTATING_EXTERNAL)
    assert bs.attention_lines(datetime(2026, 12, 22, 21, 0), tmp_path) == []                                   # 7.98 days
    assert bs.attention_lines(datetime(2026, 12, 22, 21, 35, 15), tmp_path) == []                              # exactly 8 days: still within


def test_a_copy_older_than_eight_days_is_one_attention_line(tmp_path):
    _logs(tmp_path, OFFBOX_OK, ROTATING_EXTERNAL)
    got = bs.attention_lines(datetime(2026, 12, 23, 21, 35, 15), tmp_path)
    assert len(got) == 1 and got[0].startswith(bs.ATTENTION_PREFIX)
    assert "9.0 days old" in got[0] and "2026-12-14 21:35" in got[0] and "limit 8 days" in got[0]


def test_an_aware_now_is_read_in_local_time(tmp_path):
    _logs(tmp_path, OFFBOX_OK)
    aware = datetime(2026, 12, 14, 21, 35, 15).astimezone().astimezone(timezone.utc)                           # the same instant, in UTC
    assert bs.attention_lines(aware, tmp_path, max_age_days=0.0001) == []


def test_no_verified_copy_at_all_is_said_and_missing_logs_are_not_an_error(tmp_path):
    got = bs.attention_lines(datetime(2026, 12, 15), tmp_path)                                                 # no log file
    assert len(got) == 1 and "no verified copy" in got[0] and got[0].startswith(bs.ATTENTION_PREFIX)
    _logs(tmp_path, "[2026-12-12 14:54:01] FATAL: D: cannot be mounted\n", "RESULT: LOCAL_ONLY\n")
    assert "no verified copy" in bs.attention_lines(datetime(2026, 12, 15), tmp_path)[0]


def test_a_check_that_cannot_run_is_reported_never_raised(tmp_path):
    def boom(path):
        raise RuntimeError("unreadable")
    got = bs.attention_lines(datetime(2026, 12, 15), tmp_path, read=boom)
    assert got == [f"{bs.ATTENTION_PREFIX} the off-box backup check could not run (RuntimeError)"]


def test_the_log_folder_follows_the_backup_scripts_and_can_be_overridden():
    assert bs.log_dir({}) == Path("C:/data/backups")
    assert bs.log_dir({"FONDOS_BACKUP_LOG_DIR": "X:/elsewhere"}) == Path("X:/elsewhere")
    for name, default in (("backup_offbox.sh", "/mnt/c/data/backups/offbox_copy.log"), ("backup_rotating.sh", "/mnt/c/data/backups/backup_rotating.log")):
        assert default in (ROOT / "scripts" / "mnt" / "backup" / name).read_text(encoding="utf-8"), name
    assert set(bs.LOG_FILES) == {"offbox_copy.log", "backup_rotating.log"}


def test_the_message_names_the_disk_the_scripts_copy_to(tmp_path):
    assert bs.external_disk() == "external disk E:"                                          # read from scripts/mnt/lib/external_disk.sh, not a second copy of the letter
    late, none = bs.attention_lines(datetime(2026, 12, 25), tmp_path, read=lambda p: OFFBOX_OK), bs.attention_lines(datetime(2026, 12, 25), tmp_path)
    assert "the external disk " in late[0] and "D:" not in late[0] + none[0]
    other = tmp_path / "external_disk.sh"
    other.write_text("EXT_DRIVE_DEFAULT=g\n", encoding="utf-8")
    assert bs.external_disk(other) == "external disk G:" and bs.external_disk(tmp_path / "absent.sh") == "external disk"


def test_the_backup_scripts_still_print_the_two_lines_the_check_reads():
    offbox = (ROOT / "scripts" / "mnt" / "backup" / "backup_offbox.sh").read_text(encoding="utf-8")
    rotating = (ROOT / "scripts" / "mnt" / "backup" / "backup_rotating.sh").read_text(encoding="utf-8")
    assert "OFFBOX BACKUP OK" in offbox
    assert 'echo "[$(ts)] external sets:' in rotating and '[ "$RESULT" = OK ]' in rotating


def test_every_reader_uses_the_same_prefix():
    sys.path.insert(0, str(ROOT / "scripts" / "gov" / "repo"))
    import preflight_check as pf
    assert pf.BACKUP_PREFIX == bs.ATTENTION_PREFIX
    assert f'"{bs.ATTENTION_PREFIX} the off-box backup check could not run' in (ROOT / "scripts" / "launch" / "p1p2_monthly_refresh.py").read_text(encoding="utf-8")
