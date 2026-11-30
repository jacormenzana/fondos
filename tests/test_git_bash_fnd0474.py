"""FND-0474: tests that run shell scripts or git hooks find a GNU bash through tests/_git_bash.py, never the WSL launcher that cmd.exe or
PowerShell may find first on PATH (two false FAIL receipts: 77a735d on 2026-11-27, 9e6b38b on 2026-11-30)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

import _git_bash as gb

TESTS = Path(__file__).resolve().parent


@pytest.mark.parametrize("path, wsl", [
    (r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\bash.exe", True),
    (r"C:\WINDOWS\System32\bash.exe", True),
    ("/c/Users/x/AppData/Local/Microsoft/WindowsApps/bash.exe", True),
    (r"C:\Program Files\Git\usr\bin\bash.exe", False),
    (r"C:\Program Files\Git\bin\bash.exe", False),
    ("/usr/bin/bash", False),
])
def test_the_wsl_launcher_is_recognised(path, wsl):
    assert gb.is_wsl_launcher(path) is wsl


def test_a_wsl_launcher_first_on_path_is_passed_over(monkeypatch, tmp_path):
    shim = r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\bash.exe"
    real = tmp_path / "bin" / "bash.exe"
    real.parent.mkdir()
    real.write_text("")
    monkeypatch.setattr(gb.shutil, "which", lambda name: shim if name == "bash" else None)
    monkeypatch.setattr(gb, "_from_git_install", lambda: [str(real)])
    gb.git_bash.cache_clear()
    try:
        assert gb.git_bash() == str(real)
    finally:
        gb.git_bash.cache_clear()


def test_none_when_only_the_wsl_launcher_exists(monkeypatch):
    monkeypatch.setattr(gb.shutil, "which", lambda name: r"C:\WINDOWS\System32\bash.exe" if name == "bash" else None)
    monkeypatch.setattr(gb, "_from_git_install", lambda: [])
    monkeypatch.setattr(gb, "_DEFAULT_INSTALLS", ())
    gb.git_bash.cache_clear()
    try:
        assert gb.git_bash() is None
    finally:
        gb.git_bash.cache_clear()


@pytest.mark.skipif(shutil.which("git") is None, reason="git is needed")
def test_the_real_lookup_never_returns_the_wsl_launcher():
    found = gb.git_bash()
    assert found is None or not gb.is_wsl_launcher(found)


def test_no_test_looks_bash_up_on_path_by_itself():
    """The rule this ticket fixes: a test that runs bash takes it from _git_bash, never from shutil.which("bash") directly."""
    pattern = re.compile(r"""shutil\.which\(\s*["']bash["']\s*\)""")
    offenders = [p.name for p in TESTS.rglob("*.py") if p.name != "_git_bash.py" and pattern.search(p.read_text(encoding="utf-8", errors="replace"))]
    offenders = [n for n in offenders if n != Path(__file__).name]
    assert offenders == [], offenders
