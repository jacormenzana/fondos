# shared/cycle_lock.py
# -*- coding: utf-8 -*-
"""Is the launcher's single-instance cycle lock held? A leaf module (standard library only): delivery_attest.py, which is test infrastructure, and the
read-only pre-flight both ask. Keep it free of project imports: whatever it imports becomes test infrastructure too."""
from __future__ import annotations

from pathlib import Path

LOCK_FILE = Path(__file__).resolve().parents[1] / "proyecto1" / "log" / "fondos_cycle.lock"


def cycle_lock_held(lock_file: Path = LOCK_FILE) -> bool:
    """True when ANOTHER process holds the lock. The file merely existing means nothing: the launcher holds it open with write sharing denied, so opening it
    for append fails while held."""
    if not lock_file.exists():
        return False
    try:
        with open(lock_file, "a"):
            return False
    except OSError:
        return True
