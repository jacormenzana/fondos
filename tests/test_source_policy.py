# -*- coding: utf-8 -*-
"""shared/source_policy.py is the machine mirror of doc/reglas/NORMAS_FUENTES_EVIDENCIA.md (FND-0482). These tests keep the two equal and keep the CODE
honest: a source-use scanner walks proyecto1/ and shared/ (by AST, nothing imported) and fails on any production use of a non-KIID source that no policy,
exception or ingestion allow-list entry claims. Pure: no database, no pipeline import."""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

from shared import source_policy as sp

ROOT = Path(__file__).resolve().parents[1]
NORM = ROOT / "doc" / "reglas" / "NORMAS_FUENTES_EVIDENCIA.md"
NORMAS_IMPL = ROOT / "doc" / "reglas" / "NORMAS_IMPLEMENTACION.md"
CONFIG = ROOT / "shared" / "config.py"
SILVER_DDL = ROOT / "db" / "pg" / "20_silver.sql"
INVARIANTS = ROOT / "shared" / "statistical_audit" / "catalog_invariants.py"

# ── the scanner ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# A marker names a non-KIID source: the factsheet store and its readers, the benchmark table (Morningstar rows), the distributor terms, the P2 band.
MARKERS = ("fund_factsheet_", "fund_benchmarks", "fund_distributor_terms", "factsheet_sources", "srri_nav", "credit_breakdown",
           "factsheet_hedge_evidence")
SCAN_ROOTS = ("proyecto1", "shared")
SCAN_EXCLUDE = frozenset({"shared/source_policy.py"})   # the registry holds the claims; it uses no source

# Uses that make no attribute decision: ingestion and persistence into bronze / silver, audits and reports that write nothing to fund_master, schema
# and metric catalogues. Each entry: 'path::unit' -> (kind, reason). `<module>` = module-level statements. A loader here (its return value carries
# secondary-source data) is listed in INGESTION_LOADERS so that its callers are scanned too.
INGESTION_ALLOWLIST: dict = {
    # the DB factsheet harvest (FND-0475 / FND-0476): download, parse, store; never corrects (the KIID comparison is the M1 of source_m1)
    "proyecto1/harvest/p1_factsheet_sync.py::<module>": ("ingestion", "table names of the factsheet store"),
    "proyecto1/harvest/p1_factsheet_sync.py::load_sources": ("ingestion", "reads control.factsheet_sources to plan downloads"),
    "proyecto1/harvest/p1_factsheet_sync.py::load_text_index": ("ingestion", "SHA index of stored texts"),
    "proyecto1/harvest/p1_factsheet_sync.py::load_texts": ("ingestion", "stored texts for re-parse and for factsheet_hedge_evidence"),
    "proyecto1/harvest/p1_factsheet_sync.py::mark_retired": ("ingestion", "state machine of control.factsheet_sources"),
    "proyecto1/harvest/p1_factsheet_sync.py::run": ("ingestion", "the sync step of P1_harvestFunds.bat"),
    "proyecto1/harvest/p1_factsheet_sync.py::store_states": ("ingestion", "state machine of control.factsheet_sources"),
    "proyecto1/harvest/p1_factsheet_sync.py::store_texts": ("ingestion", "writes bronze.fund_factsheet_text"),
    "proyecto1/harvest/p1_factsheet_sync.py::upsert": ("ingestion", "writes silver.fund_distributor_terms"),
    "proyecto1/harvest/p1_factsheet_sync.py::write_fields": ("ingestion", "writes silver.fund_factsheet_profile / _breakdown / _holding"),
    "proyecto1/harvest/p1_factsheet_sync.py::_extractor_drift": ("ingestion", "extractor-version drift of stored texts"),
    "proyecto1/harvest/p1_factsheet_sync.py::_store_download": ("ingestion", "stores one downloaded PDF's text"),
    "proyecto1/harvest/p1_factsheet_sync.py::_stored_canary": ("ingestion", "parse-fidelity canary on stored terms"),
    "proyecto1/harvest/p1_factsheet_sync.py::_sync_store": ("ingestion", "the sync's store pass"),
    "proyecto1/harvest/p1_factsheet_sync.py::fields_present": ("ingestion", "presence check of the factsheet field tables"),
    # fund_benchmarks: the KIID row written with the fund, the Morningstar loader, the read-only consistency audit, the export
    "proyecto1/core/fund_writer.py::_upsert_kiid_benchmark": ("persistence", "writes the KIID benchmark row (source=KIID)"),
    "proyecto1/core/fund_writer.py::upsert_fund_master": ("persistence", "writes credit_quality_source with its value when the column exists"),
    "proyecto1/src/loaders/benchmark_loader.py::_get_isins_for_load": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/src/loaders/benchmark_loader.py::_get_probe_isins": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/src/loaders/benchmark_loader.py::_load_known_raw_names": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/src/loaders/benchmark_loader.py::_print_empty_selection_summary": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/src/loaders/benchmark_loader.py::_write_benchmark": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/src/loaders/benchmark_loader.py::main": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/src/loaders/benchmark_loader.py::run_gap_analysis": ("ingestion", "Morningstar benchmark loader"),
    "proyecto1/tools/audit_benchmark_consistency.py::print_summary": ("audit_only", "read-only benchmark consistency audit"),
    "proyecto1/tools/audit_benchmark_consistency.py::run_audit": ("audit_only", "read-only benchmark consistency audit"),
    "proyecto1/src/analysis/export_p1.py::get_tables": ("report_only", "export of P1 tables"),
    # factsheet-only facts the KIID does not carry (DB's access terms; NORMAS_FUENTES_EVIDENCIA.md section 0): P3 class access, behind its own switch
    "shared/class_access.py::<module>": ("factsheet_only_fact", "DB distributor terms: no KIID counterpart"),
    "shared/class_access.py::factsheet_failing": ("factsheet_only_fact", "download-failure health line"),
    "shared/class_access.py::load_latest_terms": ("factsheet_only_fact", "DB distributor terms: no KIID counterpart"),
    "shared/class_access.py::load_access_inputs": ("factsheet_only_fact", "DB distributor terms: no KIID counterpart"),
    "shared/class_access.py::terms_table_present": ("factsheet_only_fact", "presence check of the terms table"),
    # the SQL constants of the framework's edition reader and of the FX loader (their readers are claimed by their policies); the credit breakdown module
    # holds no SQL of its own since FND-0482 (it reads through the framework's store)
    "proyecto1/core/source_m1.py::<module>": ("metadata", "SQL constants of the FX M1 loader (load_fx_context, claimed by the FX policies)"),
    "shared/factsheet_evidence/store.py::<module>": ("metadata", "SQL constant of the framework's edition reader (load_editions, claimed by its policies)"),
    # catalogues that only NAME srri_nav / the tables (a P2 metric, schema checks, owner tool registry)
    "shared/data_suspect.py::<module>": ("metadata", "P2 metric name"),
    "shared/p2_dq_gate.py::<module>": ("metadata", "P2 metric registry: domain, sample and NULL meaning of srri_nav (FND-0438)"),
    "shared/p2_dq_gate.py::_build_registry": ("metadata", "P2 metric registry"),
    "shared/p2_dq_gate.py::check_presence": ("audit_only", "P2 data-quality gate: srri_nav against its own volatility, read-only"),
    "shared/data_suspect.py::pit_panel": ("metadata", "P2 metric panel of the PIT frame"),
    "shared/metric_labels.py::legend_lines": ("metadata", "P2 metric legend"),
    "shared/owner_vault.py::wanted_by": ("metadata", "owner migration registry lookup"),
    "shared/statistical_audit/catalog_metrics.py::get_metric_spec": ("metadata", "P2 metric catalogue lookup"),
    "shared/metric_labels.py::<module>": ("metadata", "P2 metric label"),
    "shared/statistical_audit/catalog_invariants.py::<module>": ("audit_only", "statistical-audit rules (SRRI_NAV_RANGE, FACTSHEET_VOL_AGREES)"),
    "shared/statistical_audit/catalog_metrics.py::<module>": ("metadata", "P2 metric catalogue"),
    "shared/owner_vault.py::<module>": ("metadata", "owner migration registry names the table"),
    "shared/schema_checks.py::verify_db_schema": ("schema", "column alignment check"),
}
INGESTION_LOADERS = frozenset({"proyecto1/harvest/p1_factsheet_sync.py::load_texts", "shared/class_access.py::load_latest_terms"})

# config constants and audit rules of the factsheet / secondary-source family that no policy claims
CONTROL_ALLOWLIST: dict = {
    "config:FACTSHEET_SYNC_ENABLED": ("ingestion", "the harvest's factsheet step"),
    "config:FACTSHEET_REFRESH_DAYS": ("ingestion", "the harvest's refresh cadence"),
    "audit_rule:FACTSHEET_VOL_AGREES": ("audit_only", "P2 vol_ann vs the factsheet's 3-year volatility: a review item, never a write"),
}
NAMED_CONTROLS = ("HEDGING_RETRACTION_ENABLED", "GEO_MANDATE_FALLBACK_ENABLED", "NAV_VALID_FROM_ENABLED")


def _files():
    for top in SCAN_ROOTS:
        for p in sorted((ROOT / top).rglob("*.py")):
            rel = p.relative_to(ROOT).as_posix()
            if "tests" in rel.split("/") or "__pycache__" in rel or rel in SCAN_EXCLUDE:
                continue
            yield rel, p


def _units(tree):
    out, body = [], []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((n.name, n))
        elif isinstance(n, ast.ClassDef):
            for m in n.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.append((f"{n.name}.{m.name}", m))
        else:
            body.append(n)
    out.append(("<module>", ast.Module(body=body, type_ignores=[])))
    return out


def _docstring_ids(node):
    ids = set()
    for x in ast.walk(node):
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and x.body:
            f = x.body[0]
            if isinstance(f, ast.Expr) and isinstance(f.value, ast.Constant) and isinstance(f.value.value, str):
                ids.add(id(f.value))
    return ids


def _texts(node, docs):
    """(text, lineno) of every non-docstring string, name, attribute and import in `node`."""
    for x in ast.walk(node):
        line = getattr(x, "lineno", 0)
        if isinstance(x, ast.Constant) and isinstance(x.value, str) and id(x) not in docs:
            yield x.value, line
        elif isinstance(x, ast.Name):
            yield x.id, line
        elif isinstance(x, ast.Attribute):
            yield x.attr, line
        elif isinstance(x, ast.ImportFrom):
            yield x.module or "", line
            for a in x.names:
                yield a.name, line
        elif isinstance(x, ast.Import):
            for a in x.names:
                yield a.name, line


def _called(node):
    for x in ast.walk(node):
        if isinstance(x, ast.Call):
            f = x.func
            if isinstance(f, ast.Name):
                yield f.id
            elif isinstance(f, ast.Attribute):
                yield f.attr


def _executes(node) -> bool:
    return "execute" in set(_called(node)) or "executemany" in set(_called(node))


def _module_constants(tree, docs) -> set:
    """Names of module-level constants whose value names a marker (e.g. _Q_LATEST = "... silver.fund_factsheet_breakdown ..."): a marker for that file."""
    names = set()
    for n in tree.body:
        targets = n.targets if isinstance(n, ast.Assign) else ([n.target] if isinstance(n, ast.AnnAssign) else [])
        value = getattr(n, "value", None)
        if not targets or value is None:
            continue
        if any(m in t for t, _ in _texts(value, docs) for m in MARKERS):
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
    return names


def scan() -> dict:
    """{'path::unit': first line of a hit} for every unit that touches a non-KIID source, plus the callers of the loaders (one hop)."""
    units, hits = {}, {}
    for rel, p in _files():
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = _docstring_ids(tree)
        local = _module_constants(tree, docs)
        for q, node in _units(tree):
            units[f"{rel}::{q}"] = node
            for text, line in _texts(node, docs):
                if any(m in text for m in MARKERS) or (q != "<module>" and text in local):
                    hits.setdefault(f"{rel}::{q}", line)
                    break
    loaders = set(INGESTION_LOADERS)
    for item in sp.POLICIES + sp.EXCEPTIONS:
        loaders |= set(item.loaders)
    loader_names = {k.split("::")[1].split(".")[-1] for k in loaders}
    for key, node in units.items():
        if key not in hits and not key.endswith("::<module>"):
            names = set(_called(node)) & loader_names
            if names:
                hits[key] = getattr(node, "lineno", 0)
    return hits


def _claimed() -> set:
    out = set(INGESTION_ALLOWLIST)
    for item in sp.POLICIES + sp.EXCEPTIONS:
        out |= set(item.code_sources) | set(item.feeders)
    return out


def _find_unit(ref: str):
    path, _, unit = ref.partition("::")
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    for q, node in _units(tree):
        if q == unit:
            return node
    return None


def _config_values() -> dict:
    vals = {}
    for n in ast.parse(CONFIG.read_text(encoding="utf-8")).body:
        target = n.targets[0] if isinstance(n, ast.Assign) else (n.target if isinstance(n, ast.AnnAssign) else None)
        if isinstance(target, ast.Name) and getattr(n, "value", None) is not None:
            try:
                vals[target.id] = ast.literal_eval(n.value)
            except ValueError:
                vals[target.id] = None
    return vals


# ── the scanner tests ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_every_production_use_of_a_non_kiid_source_is_claimed():
    unclaimed = {k: v for k, v in scan().items() if k not in _claimed()}
    assert not unclaimed, (
        "non-KIID source used without a claim (NORMAS_FUENTES_EVIDENCIA.md section 8): add it to a policy / exception in shared/source_policy.py "
        "(code_sources, feeders, loaders) or, for ingestion / persistence / audit with no attribute decision, to INGESTION_ALLOWLIST here: "
        + ", ".join(f"{k} (line {v})" for k, v in sorted(unclaimed.items())))


def test_every_claim_names_a_unit_that_exists():
    missing = sorted(ref for ref in _claimed() | INGESTION_LOADERS if _find_unit(ref) is None)
    assert not missing, f"claims that name no function (renamed or deleted: update the claim): {missing}"


def test_allowlist_entries_are_still_hits():
    hits = scan()
    stale = sorted(k for k in INGESTION_ALLOWLIST if k not in hits)
    assert not stale, f"INGESTION_ALLOWLIST entries that no longer touch a non-KIID source (remove them): {stale}"


def test_decision_functions_are_pure_never_a_query_wrapper():
    for item in sp.POLICIES + sp.EXCEPTIONS:
        for ref in item.code_sources:
            node = _find_unit(ref)
            assert node is not None, f"{ref} does not exist"
            assert not _executes(node), f"{ref} runs a query: code_sources name the decision function, the read goes in feeders / loaders"


def test_the_scanner_catches_a_new_read_and_a_wrapper(tmp_path, monkeypatch):
    """Negative check: an unclaimed read of the factsheet store, and an unclaimed caller of a claimed loader, are both found."""
    fake = tmp_path / "proyecto1" / "core"
    fake.mkdir(parents=True)
    (fake / "newmod.py").write_text(
        "Q = 'SELECT weight FROM silver.fund_factsheet_breakdown'\n"
        "def reads(conn):\n    return conn.execute(Q).fetchall()\n"
        "def wraps(conn):\n    return _credit_factsheet_context(conn)\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    found = scan()
    assert "proyecto1/core/newmod.py::reads" in found
    assert "proyecto1/core/newmod.py::wraps" in found


# ── controls (config constants and audit rules) ────────────────────────────────────────────────────────────────────────────────────────────
def _controls_in_code() -> set:
    names = {f"config:{k}" for k in _config_values() if "FACTSHEET" in k or k in NAMED_CONTROLS}
    for x in ast.walk(ast.parse(INVARIANTS.read_text(encoding="utf-8"))):
        if isinstance(x, ast.Call) and getattr(x.func, "id", None) == "InvariantRule" and x.args:
            a = x.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and "FACTSHEET" in a.value:
                names.add(f"audit_rule:{a.value}")
    return names


def test_every_factsheet_control_is_claimed():
    claimed = set(CONTROL_ALLOWLIST)
    for item in sp.POLICIES + sp.EXCEPTIONS:
        claimed |= set(item.controls)
    found = _controls_in_code()
    assert "audit_rule:FACTSHEET_VOL_AGREES" in found, "the audit-rule parser lost FACTSHEET_VOL_AGREES"
    assert found - claimed == set(), f"unclaimed source controls: {sorted(found - claimed)}"
    assert claimed - found == set(), f"claims of controls that do not exist: {sorted(claimed - found)}"


def test_switched_statuses_agree_with_the_switch():
    cfg = _config_values()
    for item in sp.POLICIES + sp.EXCEPTIONS:
        for status in ((item.m1_status, item.m2_status) if isinstance(item, sp.SourcePolicy) else (item.status,)):
            sw = sp.switch_of(status)
            if sw is None:
                continue
            assert sw in cfg, f"{status}: {sw} is not in shared/config.py"
            want = status.startswith("enforced")
            assert bool(cfg[sw]) is want, (f"{status}: {sw} is {cfg[sw]} -- flip the status in shared/source_policy.py and "
                                           "NORMAS_FUENTES_EVIDENCIA.md section 7 in the same commit as the switch")


# ── registry invariants ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_ids_and_attributes_are_unique():
    assert len({p.attribute for p in sp.POLICIES}) == len(sp.POLICIES)
    assert len({e.id for e in sp.EXCEPTIONS}) == len(sp.EXCEPTIONS)
    assert {e.attribute for e in sp.EXCEPTIONS} <= {p.attribute for p in sp.POLICIES}


def test_m2_that_can_write_needs_an_existing_source_column():
    ddl = SILVER_DDL.read_text(encoding="utf-8")
    for p in sp.POLICIES:
        if p.m2_status.startswith(("enforced", "dormant")):
            assert p.source_column and re.search(rf"^\s+{p.source_column}\s", ddl, re.M), f"{p.attribute}: M2 {p.m2_status} without a source column"
        if not p.source_column:
            assert p.m2_status.startswith(("planned:", "forbidden")), f"{p.attribute}: no source column, so M2 must be planned or forbidden"


def test_source_value_state_matches_the_column_check_lists():
    ddl = SILVER_DDL.read_text(encoding="utf-8")
    for col, mapping in sp.SOURCE_VALUE_STATE.items():
        m = re.search(rf"CHECK \({col} IS NULL OR {col} IN \(([^)]*)\)\)", ddl)
        assert m, f"no CHECK list for {col} in 20_silver.sql"
        assert set(re.findall(r"'([a-z_]+)'", m.group(1))) == set(mapping), f"{col}: registry literals differ from the CHECK list"
        assert sp.INDETERMINATE not in mapping.values(), f"{col}: INDETERMINATE is in-memory only, never stored"
        assert set(mapping.values()) <= set(sp.STATES)
    assert sp.state_of_stored("geography_source", None) == sp.NOT_DISCOVERED


def test_divergence_rows_are_info_and_info_is_unranked():
    assert sp.DIVERGENCE_CODES == {c: "INFO" for c in ("CQ_SRC_DIVERGENCE", "GEO_SRC_DIVERGENCE", "FCY_SRC_DIVERGENCE", "HDG_SRC_DIVERGENCE",
                                                       "ACY_SRC_DIVERGENCE", "SRRI_SRC_DIVERGENCE", "OGC_SRC_DIVERGENCE", "NAT_SRC_DIVERGENCE", "FEE_SRC_DIVERGENCE", "SECT_SRC_DIVERGENCE",
                                                       "IFOC_SRC_DIVERGENCE", "ACC_SRC_DIVERGENCE")}
    for p in sp.POLICIES:
        assert p.divergence_level in (None, "INFO"), f"{p.attribute}: divergence level {p.divergence_level!r}"
    sev = _config_values()["DATA_QUALITY_SEVERITY"]
    assert sev.get("INFO", 0) == 0, "INFO got a rank in DATA_QUALITY_SEVERITY: a divergence row would raise Data_Quality_Flag (family nature arbitration)"
    with pytest.raises(ValueError):
        sp.SourcePolicy(**{**sp.policy("Geography").__dict__, "divergence_level": "WARN"})


def test_benchmark_disagreement_is_not_a_defect():
    p = sp.policy("Benchmark_Asset_Class")
    assert p.m1_status == "not_a_defect" and p.divergence_code is None


def test_secondary_never_acts_where_the_primary_has_evidence_or_the_document_is_wrong():
    on = {sp.switch_of(p.m2_status): True for p in sp.POLICIES if sp.switch_of(p.m2_status)}
    for p in sp.POLICIES:
        for state in sp.STATES:
            for cand in (None,) + sp.SECONDARY_SOURCES:
                if state in sp.FORBIDDEN_SECONDARY_STATES:
                    assert not sp.secondary_may_act(p.attribute, state, cand, switches=on)
    with pytest.raises(ValueError):
        sp.SourcePolicy(**{**sp.policy("Geography").__dict__, "allowed_states": (sp.EVIDENCED,)})
    assert not sp.secondary_may_act("Credit_Quality", sp.DEFAULT, "factsheet_db"), "a switched M2 is OFF unless the caller passes the switch"
    assert sp.secondary_may_act("Credit_Quality", sp.DEFAULT, "factsheet_db", switches={"CREDIT_QUALITY_FACTSHEET_ENABLED": True})
    assert not sp.secondary_may_act("Credit_Quality", sp.DEFAULT, "morningstar", switches={"CREDIT_QUALITY_FACTSHEET_ENABLED": True})


def test_active_exceptions_follow_their_switch():
    assert [e.id for e in sp.active_exceptions("Credit_Quality")] == []
    assert [e.id for e in sp.active_exceptions("Credit_Quality", {"CREDIT_QUALITY_FACTSHEET_ENABLED": True})] == ["EXC-CQ-PRUDENTIAL"]
    assert [e.id for e in sp.active_exceptions("Hedging_Policy", {"HEDGING_RETRACTION_ENABLED": True})] == ["EXC-HDG-KEEP"]


# ── the selection rule (section 8, FND-0484): every fund_master column the selection path reads is governed or exempt ───────────────────────────
SELECTION_GLOBS = ("proyecto3/src/*.py", "scripts/launch/p3_*.py")


def fund_master_columns() -> set:
    """The fund_master columns: the CREATE TABLE block of 20_silver.sql plus its later ADD COLUMN statements."""
    ddl = SILVER_DDL.read_text(encoding="utf-8")
    block = ddl.split("CREATE TABLE IF NOT EXISTS silver.fund_master (", 1)[1].split("\n);", 1)[0]
    cols = set(re.findall(r"^\s{4}([a-z_0-9]+)\s", block, re.M))
    for alter in re.findall(r"ALTER TABLE silver\.fund_master(.*?);", ddl, re.S):
        cols |= set(re.findall(r"ADD COLUMN IF NOT EXISTS ([a-z_0-9]+)", alter))
    return cols


def selection_modules(root: Path) -> list:
    """The P3 modules and launchers, plus the shared modules any of them imports (computed, never listed by hand)."""
    mods = [p for g in SELECTION_GLOBS for p in sorted(root.glob(g)) if "__pycache__" not in p.parts]
    shared = set()
    for m in mods:
        for x in ast.walk(ast.parse(m.read_text(encoding="utf-8"))):
            if isinstance(x, ast.ImportFrom) and x.module == "shared":
                shared |= {a.name for a in x.names}
            elif isinstance(x, ast.ImportFrom) and (x.module or "").startswith("shared."):
                shared.add(x.module.split(".")[1])
            elif isinstance(x, ast.Import):
                shared |= {a.name.split(".")[1] for a in x.names if a.name.startswith("shared.")}
    return mods + [root / "shared" / f"{s}.py" for s in sorted(shared) if (root / "shared" / f"{s}.py").exists()]


def _sql_texts(tree):
    """Every literal string, f-string (its literal parts) and '+' concatenation of literals."""
    for x in ast.walk(tree):
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            yield x.value
        elif isinstance(x, ast.JoinedStr):
            yield "".join(v.value if isinstance(v, ast.Constant) else " " for v in x.values)
        elif isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add):
            yield " ".join(p.value for p in ast.walk(x) if isinstance(p, ast.Constant) and isinstance(p.value, str))


def selection_columns(root: Path = None) -> dict:
    """{fund_master column: 'module'} for every column named by a SELECT that reads fund_master in a selection module."""
    root = root or ROOT
    fm, out = fund_master_columns(), {}
    for m in selection_modules(root):
        for t in _sql_texts(ast.parse(m.read_text(encoding="utf-8"))):
            if re.search(r"\bfund_master\b", t, re.I) and re.search(r"\bselect\b", t, re.I):
                for w in {w.lower() for w in re.findall(r"[A-Za-z_][A-Za-z_0-9]*", t)} & fm:
                    out.setdefault(w, m.relative_to(root).as_posix())
    return out


def test_every_selection_column_is_governed_or_exempt():
    read = selection_columns()
    governed = sp.governed_columns()
    assert {"fund_nature", "credit_quality", "srri", "kid_min_initial"} <= set(read), "the selection scanner lost known reads"
    missing = {c: m for c, m in read.items() if c not in governed and c not in sp.SELECTION_EXEMPT}
    assert not missing, ("fund_master columns read by the selection path with no source policy and no reasoned exemption "
                         "(NORMAS_FUENTES_EVIDENCIA.md section 8): " + ", ".join(f"{c} ({m})" for c, m in sorted(missing.items())))
    stale = sorted(set(sp.SELECTION_EXEMPT) - set(read))
    assert not stale, f"SELECTION_EXEMPT entries the selection path no longer reads (remove them): {stale}"


def test_selection_columns_have_a_live_or_planned_cross_check():
    read = selection_columns()
    for col, attr in sp.governed_columns().items():
        if col in read:
            m1 = sp.policy(attr).m1_status
            assert m1.startswith(("enforced", "dormant:", "planned:FND-")), (f"{col} ({attr}) is read by selection: its M1 is {m1!r}, not enforced, "
                                                                        "built behind its switch (dormant) or planned")
            assert "factsheet_db" in sp.policy(attr).secondary_sources, f"{col} ({attr}): selection cross-checks against the DB factsheet"


def test_selection_exemptions_are_reasoned_and_not_governed():
    fm = fund_master_columns()
    for col, reason in sp.SELECTION_EXEMPT.items():
        assert col in fm, f"SELECTION_EXEMPT {col}: not a fund_master column"
        assert len(reason.strip()) >= 10, f"SELECTION_EXEMPT {col}: the reason is mandatory"
        assert col not in sp.governed_columns(), f"{col} is both governed and exempt"
    for col in sp.governed_columns():
        assert col in fm, f"a policy governs {col!r}, which is not a fund_master column"


def test_the_selection_scanner_catches_a_new_read(tmp_path):
    """Negative check: a P3 module that reads an ungoverned column (plain, f-string, concatenation, through an imported shared module) is found."""
    (tmp_path / "proyecto3" / "src").mkdir(parents=True)
    (tmp_path / "shared").mkdir()
    (tmp_path / "proyecto3" / "src" / "newsel.py").write_text(
        "from shared import helper\n"
        "Q = 'SELECT isin, accumulation_policy FROM fund_master'\n"
        "def f(t):\n    return f\"SELECT profile FROM {t} JOIN fund_master USING (isin)\" + ''\n", encoding="utf-8")
    (tmp_path / "shared" / "helper.py").write_text("Q = 'SELECT ' + 'recommended_holding_period FROM fund_master'\n", encoding="utf-8")
    found = selection_columns(tmp_path)
    assert {"accumulation_policy", "profile", "recommended_holding_period"} <= set(found), found


def test_this_test_imports_nothing_from_the_pipeline():
    src = Path(__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+(proyecto1|core)\b", src, re.M)


# ── document parity ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cells(line: str) -> list:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _token(cell: str) -> str:
    """The first token of a cell, decoration removed: backticks and bold; a status note after the token ('(planned:FND-0482)', 'planned',
    'planificado ...') is ignored because only the first token is read."""
    words = re.sub(r"\*\*|`", "", cell).split()
    return words[0].rstrip(",;") if words else ""


def test_token_parser_strips_status_decoration():
    assert _token("`CQ_SRC_DIVERGENCE` (planned:FND-0482)") == "CQ_SRC_DIVERGENCE"
    assert _token("**`GEO_SRC_DIVERGENCE`** planned") == "GEO_SRC_DIVERGENCE"
    assert _token("`EXC-HDG-KEEP`") == "EXC-HDG-KEEP"
    assert _token("planned:FND-0482") == "planned:FND-0482"


def _doc_rows(text: str, first_re: str) -> dict:
    out = {}
    for line in text.splitlines():
        if line.startswith("|"):
            cells = _cells(line)
            tok = _token(cells[0]) if cells else ""
            if re.fullmatch(first_re, tok):
                out[tok] = cells
    return out


def test_policy_table_equals_the_registry():
    rows = _doc_rows(NORM.read_text(encoding="utf-8"), r"(" + "|".join(p.attribute for p in sp.POLICIES) + r")")
    want = {p.attribute for p in sp.POLICIES}
    assert set(rows) == want, f"section 7 policy rows differ from the registry: missing {sorted(want - set(rows))}, extra {sorted(set(rows) - want)}"
    for p in sp.POLICIES:
        c = rows[p.attribute]
        # | attribute | semantics | primary | ordered secondaries | M2 allowed in | source column | M1 | M2 | divergence code | derived |
        assert _token(c[1]) == p.semantics, p.attribute
        assert _token(c[5]) == (p.source_column or "—"), p.attribute
        assert _token(c[6]) == p.m1_status, p.attribute
        assert _token(c[7]) == p.m2_status, p.attribute
        assert _token(c[8]) == (p.divergence_code or "—"), p.attribute
        assert re.findall(r"`([a-z_0-9]+)`", c[10]) == list(p.columns), f"{p.attribute}: fund_master columns"


def test_selection_exemption_table_equals_the_registry():
    text = NORM.read_text(encoding="utf-8")
    section = text[text.index("**Columnas de la selección exentas**"):text.index("**Excepciones registradas**")]
    rows = {_token(_cells(l)[0]) for l in section.splitlines() if l.startswith("| `")}
    assert rows == set(sp.SELECTION_EXEMPT), f"section 7 exemption rows differ: missing {sorted(set(sp.SELECTION_EXEMPT) - rows)}, extra {sorted(rows - set(sp.SELECTION_EXEMPT))}"


def test_exception_table_equals_the_registry():
    rows = _doc_rows(NORM.read_text(encoding="utf-8"), r"EXC-[A-Z0-9-]+")
    want = {e.id for e in sp.EXCEPTIONS}
    assert set(rows) == want, f"section 7 exception rows differ from the registry: missing {sorted(want - set(rows))}, extra {sorted(set(rows) - want)}"
    for e in sp.EXCEPTIONS:
        c = rows[e.id]
        assert _token(c[1]) == e.attribute and _token(c[2]) == e.status, e.id


def test_divergence_codes_are_documented_in_both_norms():
    for path in (NORM, NORMAS_IMPL):
        rows = _doc_rows(path.read_text(encoding="utf-8"), r"[A-Z]+_SRC_DIVERGENCE")
        assert set(rows) == set(sp.DIVERGENCE_CODES), f"{path.name}: {sorted(rows)} vs {sorted(sp.DIVERGENCE_CODES)}"
        for code, cells in rows.items():
            assert _token(cells[1]) == sp.DIVERGENCE_CODES[code], f"{path.name}: {code} level"
