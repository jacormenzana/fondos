"""D3 seal manifest of the R6 model files (scripts/gov/repo/d3_manifest.py, PKG_R6_FREEZE section 3b).

Hermetic: the behaviour tests build a toy tree under tmp_path with a toy spec; the real-tree tests only read the committed manifest and
check that the real import closure is clean (no hashes of the live tree, so a pre-seal edit of a model file never fails this suite).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "scripts" / "gov" / "repo"))
import d3_manifest as d3  # noqa: E402

TOY_FILES = {
    "db/pg/20_silver.sql": "CREATE TABLE silver.x (a int);\n",
    "scripts/launch/P1P2_runCycle.bat": "@echo off\r\ncall :x\r\nexit /b 0\r\n",
    "scripts/launch/p1p2_monthly_refresh.py": "def backup_lines():\n    try:\n        from shared.backup_status import attention_lines\n"
                                              "    except Exception:\n        return []\n",
    "proyecto3/src/model.py": "from shared import config\nfrom shared.env_guard import check_driver\nfrom shared import backlog_client\n",
    "shared/__init__.py": "",
    "shared/config.py": "from shared import owner_vault\nX_ENABLED = True\n",
    "shared/owner_vault.py": "OWNER_TOOLS = {}\n",
    "shared/backup_status.py": "def attention_lines(now):\n    return []\n",
    "shared/backlog_client.py": "from shared import cycle_lock\n",
    "shared/cycle_lock.py": "LOCK = 1\n",
    "shared/env_guard.py": "def check_driver():\n    return True, ''\n",
    "shared/newmod.py": "Y = 1\n",
}
TOY_SPEC = {
    "explicit": [("db/pg/*.sql", "schema"), ("scripts/launch/*.bat", "launchers"),
                 ("scripts/launch/p1p2_monthly_refresh.py", "build_waits"), ("proyecto3/src/*.py", "P3")],
    "exclude": ["**/__pycache__/**"],
    "operational_exclusions": {p: {"imported_by": "x", "guard": "g", "reason": "r"}
                               for p in ("shared/owner_vault.py", "shared/backup_status.py", "shared/backlog_client.py")},
    "declared_operational": ["shared/cycle_lock.py"],
    "rulings": {"shared/env_guard.py": "MODEL-SEALED"},
    "trace_supplement": {"files": [], "subprocess": [], "dynamic_import": [], "sql_objects": [], "external_config": [], "env_overlay": []},
}


@pytest.fixture()
def toy(tmp_path, monkeypatch):
    for rel, text in TOY_FILES.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
    monkeypatch.setattr(d3, "list_files", lambda root: sorted(x.relative_to(root).as_posix() for x in Path(root).rglob("*")
                                                               if x.is_file() and x.name != "manifest.json"))
    monkeypatch.setattr(d3, "SPEC", TOY_SPEC)
    monkeypatch.setattr(d3, "ROOT", tmp_path)
    monkeypatch.setattr(d3, "MANIFEST_PATH", tmp_path / "manifest.json")
    d3.write(d3.build())
    return tmp_path


def _flip(path: Path) -> None:
    b = bytearray(path.read_bytes())
    b[0] ^= 0x01
    path.write_bytes(bytes(b))


def test_manifest_is_deterministic(toy):
    a, b = d3.build(), d3.build()
    assert a == b
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert [r["path"] for r in a["entries"]] == sorted(r["path"] for r in a["entries"])
    assert d3.verify(values=False) == (d3.RC_OK, [])


def test_categories_and_exclusions(toy):
    m = d3.build()
    cat = {r["path"]: r["category"] for r in m["entries"]}
    assert cat["db/pg/20_silver.sql"] == cat["scripts/launch/P1P2_runCycle.bat"] == cat["scripts/launch/p1p2_monthly_refresh.py"] == "explicit"
    assert cat["shared/config.py"] == cat["shared/env_guard.py"] == "import-closure"
    for p in ("shared/owner_vault.py", "shared/backup_status.py", "shared/backlog_client.py", "shared/cycle_lock.py", "shared/newmod.py"):
        assert p not in cat
    assert m["counts"]["operational_exclusions"] == 3
    assert m["violations"] == []        # cycle_lock is reached only through backlog_client, an exclusion, which is never traversed


@pytest.mark.parametrize("rel", ["db/pg/20_silver.sql", "scripts/launch/P1P2_runCycle.bat", "scripts/launch/p1p2_monthly_refresh.py",
                                 "shared/env_guard.py"])
def test_single_byte_drift_is_detected(toy, rel):
    _flip(toy / rel)
    rc, problems = d3.verify(values=False)
    assert rc == d3.RC_DRIFT
    assert any(p.startswith("DRIFT: " + rel) for p in problems)


def test_line_endings_alone_are_not_drift(toy):
    bat = toy / "scripts/launch/P1P2_runCycle.bat"
    bat.write_bytes(bat.read_bytes().replace(b"\r\n", b"\n"))
    assert d3.verify(values=False)[0] == d3.RC_OK


@pytest.mark.parametrize("rel", ["shared/owner_vault.py", "shared/backup_status.py", "shared/backlog_client.py"])
def test_edits_to_operational_files_are_ignored(toy, rel):
    (toy / rel).write_text("# operational edit\nZ = 2\n", encoding="utf-8")
    assert d3.verify(values=False) == (d3.RC_OK, [])


def test_new_shared_import_from_model_code_is_unmanifested(toy):
    model = toy / "proyecto3/src/model.py"
    model.write_text(model.read_text(encoding="utf-8") + "from shared import newmod\n", encoding="utf-8")
    rc, problems = d3.verify(values=False)
    assert rc == d3.RC_DRIFT
    assert "UNMANIFESTED import-closure file: shared/newmod.py (imported by proyecto3/src/model.py)" in problems


def test_lazy_import_is_traced(toy):
    model = toy / "proyecto3/src/model.py"
    model.write_text(model.read_text(encoding="utf-8") + "def f():\n    import shared.newmod\n", encoding="utf-8")
    assert any("shared/newmod.py" in p for p in d3.verify(values=False)[1])


def test_unexpected_operational_module_in_closure_is_a_violation(toy):
    model = toy / "proyecto3/src/model.py"
    model.write_text(model.read_text(encoding="utf-8") + "from shared import cycle_lock\n", encoding="utf-8")
    m = d3.build()
    assert m["violations"] == ["operational module entered the import closure: proyecto3/src/model.py -> shared/cycle_lock.py"]
    assert "shared/cycle_lock.py" not in {r["path"] for r in m["entries"]}
    assert d3.verify(values=False)[0] == d3.RC_DRIFT
    assert d3.main(["--rebuild"]) == d3.RC_DRIFT           # a rebuild is refused while the closure is not clean


def test_env_guard_ruling_is_enforced(toy):
    (toy / "proyecto3/src/model.py").write_text("from shared import config\n", encoding="utf-8")
    m = d3.build()
    assert any(v.startswith("ruled MODEL-SEALED but not sealed: shared/env_guard.py") for v in m["violations"])


def test_verify_exits_non_zero_on_missing_or_modified_entries(toy, capsys):
    assert d3.main(["--verify", "--no-values"]) == d3.RC_OK
    (toy / "db/pg/20_silver.sql").unlink()
    assert d3.main(["--verify", "--no-values"]) == d3.RC_DRIFT
    assert "MISSING sealed file: db/pg/20_silver.sql" in capsys.readouterr().out
    (toy / "manifest.json").unlink()
    assert d3.main(["--verify", "--no-values"]) == d3.RC_MISSING


def test_rebuild_keeps_value_seals(toy):
    m = d3.load()
    m["value_seals"] = {"scenarios": ["s1"], "score_as_of": [], "tables": {}}
    d3.write(m)
    assert d3.main(["--rebuild"]) == d3.RC_OK
    assert d3.load()["value_seals"]["scenarios"] == ["s1"]


class _FakeConn:
    def __init__(self, data):
        self.data, self.sql = data, []

    def execute(self, sql, params=None):
        self.sql.append(sql)
        table = next(t for t in d3.VALUE_TABLES if f" gold.{t} " in sql)
        rows = self.data[table]
        return type("R", (), {"fetchall": lambda _self: rows})()


def test_value_checksums_are_read_only_and_detect_drift():
    data = {"portfolio_scenarios": [("s1", "Defensiva", "R1", "2027-01-31", None)],
            "portfolio_weights": [("s1", "LU0000000001", "RF", 0.5, None, None)],
            "fund_scores": [("LU0000000001", "RF", "v1", "R1", "2027-01-31", "2027-01-31", 1, 0.7, 0.7, 1.0, None, "{}", None)]}
    conn = _FakeConn(data)
    seal = d3.value_checksums(conn, ["s1"], ["2027-01-31"])
    assert all(s.lstrip().upper().startswith("SELECT ") for s in conn.sql)
    assert d3.verify_values(seal, _FakeConn(data)) == []
    data["portfolio_weights"] = [("s1", "LU0000000001", "RF", 0.5000000001, None, None)]
    assert d3.verify_values(seal, _FakeConn(data)) == ["VALUE DRIFT: portfolio_weights (1 -> 1 rows)"]


def test_value_checksums_issue_one_select_per_table_and_nothing_else():
    conn = _FakeConn({t: [] for t in d3.VALUE_TABLES})
    d3.value_checksums(conn, ["s1"], ["2027-01-31"])
    assert len(conn.sql) == 3 and all(s.upper().startswith("SELECT ") and ";" not in s for s in conn.sql)
    assert not any(w in s.upper() for s in conn.sql for w in ("INSERT ", "UPDATE ", "DELETE ", "TRUNCATE ", " INTO "))


def test_rows_digest_is_order_and_bit_sensitive():
    assert d3.rows_digest([(1, 0.1)]) == d3.rows_digest([(1, 0.1)])
    assert d3.rows_digest([(1, 0.1)]) != d3.rows_digest([(1, 0.1 + 1e-17 + 1e-16)])
    assert d3.rows_digest([(1,), (2,)]) != d3.rows_digest([(2,), (1,)])
    assert d3.rows_digest([(None,)]) != d3.rows_digest([("None",)])


# ── the real tree: the committed manifest and the ruling (read-only) ────────

def test_committed_manifest_carries_the_rulings():
    m = d3.load(_ROOT / "scripts" / "gov" / "repo" / "d3_manifest.json")
    assert m is not None and m["schema"] == d3.MANIFEST_SCHEMA
    cat = {r["path"]: r["category"] for r in m["entries"]}
    assert cat["shared/env_guard.py"] == "import-closure"
    assert cat["scripts/launch/p1p2_monthly_refresh.py"] == "explicit"
    assert cat["db/pg/20_silver.sql"] == cat["db/pg/00_roles_schemas.sql"] == "explicit"
    assert cat["scripts/audit/stat/run_statistical_audit.py"] == "explicit"
    assert cat["scripts/audit/p1/verify_fund_currency.py"] == "static-supplement"
    assert {e["path"] for e in m["operational_exclusions"]} == {"shared/owner_vault.py", "shared/backlog_client.py", "shared/backup_status.py"}
    assert not set(cat) & {"shared/owner_vault.py", "shared/backlog_client.py", "shared/backup_status.py"}
    assert m["violations"] == []


def test_real_tree_import_closure_is_clean():
    """A new import of a declared-operational module from sealed code fails here, before it can weaken the seal."""
    assert d3.build(_ROOT, d3.SPEC)["violations"] == []
