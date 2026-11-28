"""tests/test_watcher_state_fnd0465.py -- the watcher lock counts only when its process is a watcher, and a watcher that is down is said (FND-0465).

Pure functions with stubs: no process is inspected, nothing is started.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT), str(_ROOT / "scripts" / "gov" / "backlog")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from shared import watcher_state as ws  # noqa: E402
import owner_deploy as od  # noqa: E402

CMD = r'"C:\env\pythonw.exe" "C:\desarrollo\fondos\scripts\gov\backlog\owner_deploy.py" watch'


@pytest.mark.parametrize("info, expected", [
    (("pythonw.exe", CMD), True),
    (("python.exe", r"C:\env\python.exe C:\x\owner_deploy.py watch --console"), True),
    (("conhost.exe", r"\??\C:\WINDOWS\system32\conhost.exe 0x4"), False),                 # the incident: the id was reused
    (("python.exe", r"C:\env\python.exe -m pytest tests"), False),                        # another Python process with the old id
    (("python.exe", r"C:\env\python.exe C:\x\owner_deploy.py check"), False),             # `check` holds no lock
    (("python.exe", ""), True),                                                           # command line not visible: assume it, never start a second one
    (None, False),
])
def test_only_a_watcher_holds_the_lock(info, expected):
    assert ws.is_watcher(info) is expected


def test_a_lock_with_a_reused_pid_is_taken_over(tmp_path):
    lock = tmp_path / "w.lock"
    lock.write_text("14100", encoding="utf-8")
    reused = lambda pid: ws.watcher_alive(pid, info=lambda p: ("conhost.exe", "conhost.exe 0x4"))
    assert od.acquire_lock(lock, pid=200, alive=reused) and lock.read_text(encoding="utf-8") == "200"


def test_a_live_watcher_keeps_the_lock(tmp_path):
    lock = tmp_path / "w.lock"
    lock.write_text("14100", encoding="utf-8")
    live = lambda pid: ws.watcher_alive(pid, info=lambda p: ("pythonw.exe", CMD))
    assert not od.acquire_lock(lock, pid=200, alive=live)


def test_when_the_process_cannot_be_inspected_the_lock_is_held():
    def broken(pid):
        raise OSError("no access")

    assert ws.watcher_alive(1, info=broken) is True


def test_the_default_check_of_the_watcher_is_the_watcher_check():
    assert od.acquire_lock.__defaults__[-1] is ws.watcher_alive
    assert "shared/watcher_state.py" in od.WATCH_CODE and od.state_path is ws.state_path


def test_status_reads_the_lock(tmp_path):
    lock = tmp_path / "w.lock"
    assert ws.watcher_status(lock, alive=lambda p: True)["running"] is False                 # no lock file
    lock.write_text("77", encoding="utf-8")
    assert ws.watcher_status(lock, alive=lambda p: True) == {"running": True, "pid": 77, "detail": "pid 77"}
    down = ws.watcher_status(lock, alive=lambda p: False)
    assert down["running"] is False and "not a watcher" in down["detail"]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_cycle_report_says_when_the_watcher_is_down():
    cr = _load("cycle_report_0465", "scripts/launch/p1p2_cycle_report.py")
    assert cr.deploy_watcher_lines({"running": True, "pid": 1, "detail": "pid 1"}) == []
    lines = cr.deploy_watcher_lines({"running": False, "pid": 14100, "detail": "the lock names pid 14100, which is not a watcher"})
    assert len(lines) == 1 and "DOWN" in lines[0] and "14100" in lines[0]
    assert cr.deploy_watcher_lines(None) == []


def test_the_preflight_cautions_when_the_watcher_is_down():
    pf = _load("preflight_0465", "scripts/gov/repo/preflight_check.py")
    assert pf.watcher_cautions({"running": True}) == [] and pf.watcher_cautions(None) == []
    got = pf.watcher_cautions({"running": False, "detail": "no readable lock file: no watcher has been started"})
    assert len(got) == 1 and "DOWN" in got[0]
