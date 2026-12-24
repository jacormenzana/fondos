# -*- coding: utf-8 -*-
"""shared/backup_status.py -- is the copy of the live database on the external disk overdue? (FND-0488.) Read-only, never raises.

The newest VERIFIED copy on that disk is the newer of two log lines the backup scripts write only after checking what they copied:
  * `=== [YYYY-MM-DD HH:MM:SS] OFFBOX BACKUP OK`  in offbox_copy.log     (scripts/mnt/backup/backup_offbox.sh: SHA-256 compare + PITR sync, exit 0)
  * `[YYYY-MM-DD HH:MM:SS] external sets: ...`    in backup_rotating.log (scripts/mnt/backup/backup_rotating.sh: printed only after a SHA-256-verified
                                                                          copy of the dump set to that disk)
The tasks run weekly, on Saturday afternoon, with an hourly retry (scripts/mnt/sched/register_backup_tasks.ps1), so a copy older than OFFBOX_MAX_AGE_DAYS
(one week plus one day of slack) means a missed Saturday: on 2026-12-05 and 2026-12-12 D: was not connected and nothing said so for two weeks.

Readers: the daily missed-run check of the monthly tasks (scripts/launch/p1p2_monthly_refresh.py `overdue`, a local message box) and the session
pre-flight (scripts/gov/repo/preflight_check.py). The log folder is the one the backup scripts write to (their default /mnt/c/data/backups seen from
Windows); FONDOS_BACKUP_LOG_DIR overrides it. The letter in the message comes from the one file that names the disk (scripts/mnt/lib/external_disk.sh).
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

OFFBOX_MAX_AGE_DAYS = 8
DEFAULT_LOG_DIR = Path("C:/data/backups")
LOG_FILES = ("offbox_copy.log", "backup_rotating.log")
ATTENTION_PREFIX = "BACKUP:"
DISK_FILE = Path(__file__).resolve().parents[1] / "scripts" / "mnt" / "lib" / "external_disk.sh"

_LETTER = re.compile(r"^EXT_DRIVE_DEFAULT=([A-Za-z])\s*$", re.M)
_PATTERNS = (
    re.compile(r"^=== \[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] OFFBOX BACKUP OK\s*$"),
    re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] external sets: "),
)


def log_dir(environ=None) -> Path:
    environ = os.environ if environ is None else environ
    return Path(environ.get("FONDOS_BACKUP_LOG_DIR") or DEFAULT_LOG_DIR)


def newest_verified(texts: "list[str]") -> Optional[datetime]:
    """The newest verified-copy time found in the given log texts, or None. Pure."""
    best = None
    for text in texts:
        for line in text.splitlines():
            for pat in _PATTERNS:
                m = pat.match(line.rstrip("\r"))
                if m:
                    ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                    best = ts if best is None or ts > best else best
    return best


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def external_disk(path: Path = DISK_FILE) -> str:
    """'external disk E:', with the letter the backup scripts use; without a letter when that file cannot be read."""
    m = _LETTER.search(_read(path) or "")
    return f"external disk {m.group(1).upper()}:" if m else "external disk"


def attention_lines(now: datetime, folder: Optional[Path] = None, max_age_days: float = OFFBOX_MAX_AGE_DAYS,
                    read: Callable[[Path], Optional[str]] = _read) -> list:
    """[] while the newest verified copy on the external disk is at most `max_age_days` old; otherwise ONE line starting with ATTENTION_PREFIX. `now` is local time
    (naive) or aware (converted to local), like the log stamps. Never raises: an unreadable log is reported, not fatal."""
    try:
        folder = folder or log_dir()
        local_now = now.astimezone().replace(tzinfo=None) if now.tzinfo else now
        texts = [t for t in (read(folder / name) for name in LOG_FILES) if t is not None]
        newest = newest_verified(texts)
        if newest is None:
            return [f"{ATTENTION_PREFIX} no verified copy on the {external_disk()} found in {folder} ({', '.join(LOG_FILES)}): connect it and run the "
                    f"'Fondos PG offbox copy' and 'Fondos PG backup (rotating)' tasks"]
        age = (local_now - newest).total_seconds() / 86400
        if age <= max_age_days:
            return []
        return [f"{ATTENTION_PREFIX} the newest verified copy on the {external_disk()} is {age:.1f} days old ({newest:%Y-%m-%d %H:%M}; limit {max_age_days:g} "
                f"days): connect it before the Saturday tasks (14:48), or run 'Fondos PG offbox copy' and 'Fondos PG backup (rotating)' now"]
    except Exception as exc:                                   # noqa: BLE001 -- a check that cannot run is reported, never crashes its caller
        return [f"{ATTENTION_PREFIX} the off-box backup check could not run ({type(exc).__name__})"]
