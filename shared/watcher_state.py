"""
shared/watcher_state.py -- where the owner's deploy watcher keeps its state, and whether it is really running (FND-0465).

The watcher (scripts/gov/backlog/owner_deploy.py watch) publishes master and applies pending backlog DDL. Its lock file holds a process id. Windows reuses ids: on 2026-11-28 the id of a
dead watcher belonged to an unrelated conhost.exe, so every start said "another watcher is running" and none ran, silently. A lock therefore counts only when its process IS a watcher.

Used by the watcher (single instance), the pre-flight and the cycle report (a watcher that is down is said, one implementation, P#11). Standard library only.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def state_path(environ: Optional[dict] = None) -> Path:
    env = os.environ if environ is None else environ
    if env.get("FONDOS_DEPLOY_STATE"):
        return Path(env["FONDOS_DEPLOY_STATE"])
    return Path(env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / "fondos" / "deploy_state.json"


def lock_path(environ: Optional[dict] = None) -> Path:
    return state_path(environ).with_name("owner_deploy.lock")


def process_info(pid: int, run: Callable = subprocess.run) -> Optional[tuple]:
    """(image name, command line) of the process `pid`; None when no process has that id. Raises when it cannot be asked."""
    if os.name != "nt":
        try:
            raw = Path(f"/proc/{int(pid)}/cmdline").read_bytes().split(b"\0")
        except FileNotFoundError:
            return None
        return (Path(raw[0].decode("utf-8", "replace")).name, " ".join(x.decode("utf-8", "replace") for x in raw if x))
    script = (f"Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}' -ErrorAction Stop | ForEach-Object {{ $_.Name + '|' + $_.CommandLine }}")
    r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=60, creationflags=_NO_WINDOW)
    if r.returncode != 0:
        raise OSError(f"the process list could not be read (rc {r.returncode})")
    line = r.stdout.strip()
    if not line:
        return None
    name, _sep, cmd = line.partition("|")
    return (name, cmd)


def is_watcher(info: Optional[tuple]) -> bool:
    """True when the process (image name, command line) is a deploy watcher. A Python process whose command line cannot be seen counts as one: never start a second watcher on a doubt. Pure."""
    if info is None:
        return False
    name, cmd = info
    if not str(name or "").lower().startswith("python"):
        return False
    if not cmd:
        return True
    return "owner_deploy" in cmd and "watch" in cmd.split("owner_deploy", 1)[1]


def watcher_alive(pid: int, info: Callable = process_info) -> bool:
    """True when `pid` is a running watcher. When the process cannot be inspected the lock is treated as held (the safe side for single instance)."""
    try:
        return is_watcher(info(pid))
    except Exception:                                          # noqa: BLE001 -- cannot tell: held
        return True


def watcher_status(lock: Optional[Path] = None, alive: Callable = watcher_alive) -> dict:
    """{'running': bool, 'pid': int | None, 'detail': str} from the lock file. Read-only; never raises."""
    path = Path(lock) if lock else lock_path()
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return {"running": False, "pid": None, "detail": "no readable lock file: no watcher has been started"}
    if alive(pid):
        return {"running": True, "pid": pid, "detail": f"pid {pid}"}
    return {"running": False, "pid": pid, "detail": f"the lock names pid {pid}, which is not a watcher"}


DOWN_TEXT = ("deploy watcher DOWN: master is not published by itself and pending backlog DDL is not applied; start it with "
             "`python scripts/gov/backlog/owner_deploy.py watch` (it also starts at logon)")
