# proyecto1/tests/test_classify_utils_single_copy_fnd0477.py
# -*- coding: utf-8 -*-
"""
FND-0477: P1 reaches its modules by two names (`core.X` with proyecto1/ on sys.path, `proyecto1.core.X` with the repo root on it).
Python keys modules by name, so a process that used both loaded classify_utils -- the single source of the normalisation maps (R-1,
P#11) -- twice: two copies of every map and pattern. The production entry point run_block.py did (verified 2026-12-04), and under
pytest the copies stopped sharing their compiled patterns, which failed test_one_definition_serves_both_detectors in every full receipt.

The guard is generic: no P1 module may be loaded as two different objects by the import graph of run_block.py.

    python -m pytest proyecto1/tests/test_classify_utils_single_copy_fnd0477.py -q
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_P1 = _ROOT / "proyecto1"

_PROBE = r"""
import sys
import run_block  # noqa: F401  -- the production entry point's import graph, nothing executed (main is under __name__)
pairs = [(n, "proyecto1." + n) for n in list(sys.modules) if n.startswith("core.")]
twice = sorted(a for a, b in pairs if b in sys.modules and sys.modules[a] is not sys.modules[b])
print("TWICE=" + ",".join(twice))
print("ALIASED=" + str(sys.modules.get("proyecto1.core.classify_utils") is sys.modules["core.classify_utils"]))
"""


def test_the_production_entry_point_loads_no_p1_module_twice():
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", _PROBE], cwd=str(_P1), capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    lines = dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)
    assert lines.get("TWICE") == "", f"P1 modules loaded as two objects: {lines.get('TWICE')}"
    assert lines.get("ALIASED") == "True"


def test_both_names_give_the_same_module_in_process():
    for p in (str(_ROOT), str(_P1)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import core.classify_utils as a
    import proyecto1.core.classify_utils as b
    assert a is b
    from core import fund_characterizer, kiid_parser
    assert fund_characterizer.HEDGED_CLASS_CODE_RE is a.HEDGED_CLASS_CODE_RE is kiid_parser.HEDGED_CLASS_CODE_RE


def test_a_copy_loaded_by_path_under_another_name_stays_isolated():
    """The alias is registered only under the two canonical names: a test that loads the file by path must not plant its copy."""
    before = {n: sys.modules.get(n) for n in ("core.classify_utils", "proyecto1.core.classify_utils")}
    spec = importlib.util.spec_from_file_location("_cu_isolated_fnd0477", _P1 / "core" / "classify_utils.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    after = {n: sys.modules.get(n) for n in before}
    assert after == before and all(v is not mod for v in after.values())
