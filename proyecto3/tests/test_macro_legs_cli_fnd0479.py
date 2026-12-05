# proyecto3/tests/test_macro_legs_cli_fnd0479.py
# -*- coding: utf-8 -*-
"""
FND-0479 Phase 1b: the PIT CLI's macro-leg options (--macro-legs, --macro-families) and the manifest fields the gate reads (macro_legs,
git_sha_full, code_hash, clean_tree, scorer_cfg = the scorer parameters hash). The Backtester is the stub of test_p3_pit_backtest_cli; git is stubbed. No DB (R-7).

    python -m pytest proyecto3/tests/test_macro_legs_cli_fnd0479.py -q
"""

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proyecto3.tests import test_p3_pit_backtest_cli as base

cli = base.cli


class _Stub(base._StubBacktester):
    def pit_crisis_variants(self, **kw):                     # --macro-variant runs it (FND-0224); its content is not what these tests pin
        import pandas as pd
        return pd.DataFrame({"scope": ["crisis"], "variant": ["z_vix"], "z_cut": [1.0]})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path / "log")
    _Stub.calls = {}
    _Stub._instance = _Stub()
    monkeypatch.setattr(cli, "Backtester", _Stub)
    monkeypatch.setattr(cli, "_git", lambda *a: "" if a[0] == "status" else "f" * 40 + "\n")
    return tmp_path


def _manifest(out):
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


def test_default_follows_the_switch_and_records_it(env):
    out = env / "out"
    assert cli.main(["--isins", "A,B", "--out-dir", str(out)], conn=base._Conn()) == 0
    kw = _Stub.calls["run_pit"]
    assert kw["macro_legs"] is False and kw["macro_families"] is None
    m = _manifest(out)
    assert m["macro_legs"] == {"cli": None, "enabled": False, "families": None, "signature": None}
    assert m["clean_tree"]["clean"] is True and m["clean_tree"]["paths"] == list(cli.CLEAN_TREE_PATHS)
    assert len(m["code_hash"]) == 64 and m["git_sha_full"] == "f" * 40 and m["scorer_cfg"]
    assert m["cache_keys"] == {}                                               # the stub run has none; a real run records risk / macro / score


def test_on_is_forwarded_with_its_families_and_signature(env):
    out = env / "out"
    cli.main(["--isins", "A,B", "--macro-variant", "iterative_hy", "--macro-legs", "on", "--macro-families", "inflation", "--out-dir", str(out)],
             conn=base._Conn())
    kw = _Stub.calls["run_pit"]
    assert kw["macro_legs"] is True and kw["macro_families"] == ("inflation",) and kw["macro_variant"] == "iterative_hy"
    legs = _manifest(out)["macro_legs"]
    assert legs["enabled"] is True and legs["families"] == ["inflation"] and legs["signature"]["families"] == ["inflation"]
    assert set(legs["signature"]["legs"]) == {"hy_malus", "hy_bonus", "vix_malus", "oil_bonus", "rate_malus"}


def test_both_families_default_to_the_active_ones(env):
    out = env / "out"
    cli.main(["--isins", "A,B", "--macro-variant", "iterative_hy", "--macro-legs", "on", "--out-dir", str(out)], conn=base._Conn())
    assert _Stub.calls["run_pit"]["macro_families"] == ("crisis", "inflation")


@pytest.mark.parametrize("argv, msg", [
    (["--macro-legs", "on"], "--macro-variant iterative_hy"),
    (["--macro-variant", "iterative_hy", "--macro-legs", "on", "--macro-families", "crisis,oops"], "--macro-families"),
])
def test_bad_choices_stop_before_any_connection(env, argv, msg):
    with pytest.raises(SystemExit, match=msg):
        cli.main(["--isins", "A,B"] + argv, conn=None)


def test_a_dirty_code_tree_is_recorded(env, monkeypatch):
    monkeypatch.setattr(cli, "_git", lambda *a: " M proyecto3/src/fund_scorer.py\n?? scripts/x.py\n" if a[0] == "status" else "f" * 40)
    rec = cli.clean_tree_record()
    assert rec["clean"] is False and len(rec["dirty"]) == 2


def test_an_unreadable_git_is_not_clean(monkeypatch):
    def boom(*a):
        raise RuntimeError("no git")
    monkeypatch.setattr(cli, "_git", boom)
    assert cli.clean_tree_record()["clean"] is None and cli.git_sha_full() is None


def test_the_code_hash_reads_the_scorer_sources(tmp_path):
    (tmp_path / "proyecto3" / "src" / "sub").mkdir(parents=True)
    (tmp_path / "shared").mkdir()
    (tmp_path / "proyecto3" / "src" / "a.py").write_text("x = 1\n")
    (tmp_path / "proyecto3" / "src" / "sub" / "b.py").write_text("y = 2\n")
    (tmp_path / "shared" / "config.py").write_text("Z = 3\n")
    (tmp_path / "shared" / "other.py").write_text("W = 4\n")
    h1 = cli.code_hash(tmp_path)
    (tmp_path / "shared" / "other.py").write_text("W = 5\n")                 # not part of the hash
    assert cli.code_hash(tmp_path) == h1
    (tmp_path / "proyecto3" / "src" / "sub" / "b.py").write_text("y = 3\n")
    assert cli.code_hash(tmp_path) != h1
