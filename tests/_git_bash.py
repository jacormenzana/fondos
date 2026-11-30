"""
tests/_git_bash.py -- the one way a test finds the GNU bash it runs shell scripts and git hooks with (FND-0474).

`shutil.which("bash")` returns whatever comes first on PATH. In a cmd.exe or PowerShell session on Windows that is often the WSL launcher
(`...\\WindowsApps\\bash.exe` or `...\\System32\\bash.exe`): the scripts then run inside WSL, cannot see the Windows temp paths and the
Windows git, and the hook and log-routing tests fail falsely (receipts on 77a735d, 2026-11-27, and 9e6b38b, 2026-11-30: 6 failed + 21 errors).
This helper never returns a WSL launcher: it takes the bash on PATH only when it is not one, else the bash of the Git for Windows install
that `git --exec-path` points at, else the default install folders. None when no GNU bash exists (the caller skips or fails, as it decides).
"""
from __future__ import annotations

import functools
import shutil
import subprocess
from pathlib import Path
from typing import Optional

_WSL_LAUNCHER_MARKERS = ("\\windowsapps\\", "\\system32\\", "/windowsapps/", "/system32/")
_DEFAULT_INSTALLS = (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe",
                     r"C:\Program Files (x86)\Git\bin\bash.exe")


def is_wsl_launcher(path: str) -> bool:
    """True for the Windows WSL launcher (`bash.exe` under WindowsApps or System32), which runs scripts inside WSL."""
    return any(m in path.lower() for m in _WSL_LAUNCHER_MARKERS)


def _from_git_install() -> list:
    """The bash executables of the Git for Windows install that the `git` on PATH belongs to (`<root>/mingw64/libexec/git-core`)."""
    git = shutil.which("git")
    if not git:
        return []
    try:
        exec_path = subprocess.run([git, "--exec-path"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return []
    if not exec_path:
        return []
    root = Path(exec_path).parents[2]
    return [str(root / "bin" / "bash.exe"), str(root / "usr" / "bin" / "bash.exe")]


@functools.lru_cache(maxsize=None)
def git_bash() -> Optional[str]:
    """The path of a GNU bash that is not the WSL launcher, or None."""
    on_path = shutil.which("bash")
    candidates = [on_path] if on_path and not is_wsl_launcher(on_path) else []
    candidates += _from_git_install() + list(_DEFAULT_INSTALLS)
    for cand in candidates:
        if cand and Path(cand).exists() and not is_wsl_launcher(cand):
            return cand
    return None
