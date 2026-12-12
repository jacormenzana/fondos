# proyecto3/tests/test_promotion_gate_negative_pg.py
# -*- coding: utf-8 -*-
"""
FND-0251 -- negative-test matrix of the promotion gate. Each case plants ONE defect in a throwaway Postgres (toy tables in a per-test schema,
the migration's own lifecycle DDL, the audit tables cloned from the real control DDL) and drives the REAL CLI (`p3_promote_scenario.main`):
it must refuse (RC 1), write exactly one P3_SCENARIO_PROMOTION_BLOCKED row, change no status and name the gate. A positive control
(the same world without the defect) must promote, so a refusal is never an artefact of the fixture.

What this certifies is the GATE LOGIC and its wiring to real SQL. It does not certify detector coverage: a defect no audit rule detects
is not in `audit_finding` and cannot be blocked here (the coverage gate only shrinks that blind spot).

    python scripts/gov/delivery/run_pg_tests.py -- proyecto3/tests/test_promotion_gate_negative_pg.py
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "launch"))
from scenario_pg_support import db, statuses  # noqa: E402,F401  (db is a fixture)

import p3_promote_scenario as cli  # noqa: E402

SCENARIO = "legacy_c"                                    # the DRAFT of the shared fixture
FUNDS = ["LU0000000001", "LU0000000002", "LU0000000003", "LU0000000004"]
OUTSIDE = "LU0000000099"                                  # a universe fund that is not in the scenario
RUN = "post_test_p2"
BUILT = datetime(2026, 10, 11, 9, 0, tzinfo=timezone.utc)
AUDITED = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
TODAY = date.today()
RULE = "WINDOW_FISHER_IDENTITY"


class _KeepOpen:
    """The CLI closes its connection in `finally`; the fixture's connection must survive the call."""
    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    def close(self):
        pass


@pytest.fixture
def world(db, monkeypatch):
    conn = db
    conn.execute("ALTER TABLE fund_master ADD COLUMN fund_currency text, ADD COLUMN hedging_policy text, "
                 "ADD COLUMN asset_currency text, ADD COLUMN in_current_universe smallint NOT NULL DEFAULT 1, "
                 "ADD COLUMN fund_family_id text, ADD COLUMN management_company text")
    # FND-0446 (T-DUPLICATE-FUND): the gate reads the monthly NAV (and the FX rates of the EUR view). Empty here: nothing is compared by returns.
    conn.execute("CREATE TABLE fund_nav_monthly (LIKE bronze.fund_nav_monthly INCLUDING ALL)")
    conn.execute("CREATE TABLE series_macro (LIKE bronze.series_macro INCLUDING ALL)")
    from shared import eur_nav
    eur_nav.reset_cache()                                      # rates and currencies are cached per process: never those of another test
    for t in ("audit_finding", "audit_finding_isin", "audit_accepted_finding", "audit_run", "audit_exception_event"):
        conn.execute(f"CREATE TABLE {t} (LIKE control.{t} INCLUDING ALL)")          # real CHECK constraints and defaults, no FK
    # FND-0261 (AUDIT_COMPLETENESS_CONTRACT_ENABLED ON): the evidence is the run's header, written with its rows by --persist
    conn.execute("INSERT INTO audit_run (run_id, domain, scope, status, started_at) VALUES (%s, 'p2_metrics', 'FULL', 'PASS_WITH_WARNINGS', %s)",
                 (RUN, AUDITED))
    for isin in FUNDS + [OUTSIDE]:
        conn.execute("INSERT INTO fund_master (isin, fund_nature, fund_currency, hedging_policy, asset_currency) "
                     "VALUES (%s, 'Mixtos', 'EUR', 'Unhedged', 'EUR')", (isin,))
    for isin in FUNDS:
        conn.execute("INSERT INTO portfolio_weights (scenario_id, isin, block, weight) VALUES (%s, %s, 'Equilibrada', 0.25)", (SCENARIO, isin))
    conn.execute("UPDATE portfolio_scenarios SET built_at = %s WHERE scenario_id = %s", (BUILT, SCENARIO))
    conn.execute("INSERT INTO audit_finding (run_id, domain, block, rule_id, rule_class, severity, group_key, isin, evidence, detected_at) "
                 "VALUES (%s, 'p2_metrics', 'BLOCK4', 'OUTLIER_MAD_Z', 'STATISTICAL_ANOMALY', 'ALARM', 'sharpe|since_inception', %s, "
                 "'robust z 6', %s)", (RUN, FUNDS[0], AUDITED))          # a statistical anomaly ON the scenario: must never block
    conn.commit()

    import shared.config as _cfg
    monkeypatch.setattr(_cfg, "DATA_SUSPECT_ENABLED", False)     # FND-0394: this world has no fund_metrics (D-DATA-SUSPECT would fail closed, correctly); these tests are about the other controls
    monkeypatch.setattr(_cfg, "P3_PROMOTION_FREEZE", {})         # FND-0492: no owner freeze in this world; the freeze has its own case below
    monkeypatch.setattr(_cfg, "P3_REPORT_SEAL_GATE_ENABLED", False)   # FND-0492: no report files in this world; the seal has its own case below
    import shared.db
    import shared.backlog_client as bc
    import proyecto3.src.data_freshness as df
    import proyecto3.src.regime_classifier as rcl
    state = {"stale": []}
    monkeypatch.setattr(shared.db, "get_connection", lambda: _KeepOpen(conn))
    monkeypatch.setattr(df, "check_universe_freshness", lambda c, clf: [type("C", (), {"name": n, "ok": False})() for n in state["stale"]])
    monkeypatch.setattr(df, "stale_checks", lambda checks: list(checks))
    monkeypatch.setattr(rcl, "RegimeClassifier", lambda c: object())
    monkeypatch.setattr(bc, "get_action_point_status", lambda ap_id: "OPEN")      # never the live backlog from a test
    monkeypatch.setattr(cli, "_git_state", lambda: "git test clean")
    return conn, state


def _hard_finding(conn, isins, rule=RULE, severity="ALARM", run=RUN, at=AUDITED):
    conn.execute("INSERT INTO audit_finding (run_id, domain, block, rule_id, rule_class, severity, group_key, evidence, detected_at) "
                 "VALUES (%s, 'p2_metrics', 'BLOCK5', %s, 'HARD_INVARIANT', %s, %s, '40/2809 rows violate', %s)",
                 (run, rule, severity, rule, at))
    for isin in isins:
        conn.execute("INSERT INTO audit_finding_isin (run_id, domain, rule_id, group_key, isin) VALUES (%s, 'p2_metrics', %s, %s, %s)",
                     (run, rule, rule, isin))
    conn.commit()


def _accept_legacy(conn, isin, expires, rule=RULE, ap="FND-0250"):
    """The pre-FND-0263 direct write: a projection row with no history behind it."""
    conn.execute("INSERT INTO audit_accepted_finding (domain, rule_id, isin, ap_id, reason, accepted_at, expires_at) "
                 "VALUES ('p2_metrics', %s, %s, %s, 'known residual', %s, %s)", (rule, isin, ap, TODAY - timedelta(days=60), expires))
    conn.commit()


def _accept(conn, isin, expires, rule=RULE, ap="FND-0250"):
    """A governed residual (AUDIT_EXCEPTION_EVENTS_ENABLED is ON): GRANT + APPROVE events dated when it was accepted, and the projection
    row they fold to. Written directly (like the migration's backfill) so an already-expired residual can be seeded too."""
    accepted = TODAY - timedelta(days=60)
    (gid,) = conn.execute("INSERT INTO audit_exception_event (event_ts, event_type, domain, rule_id, isins, ap_id, reason, expires_at, actor) "
                          "VALUES (%s::date::timestamptz, 'GRANT', 'p2_metrics', %s, %s, %s, 'known residual', %s, 'test') RETURNING event_id",
                          (accepted, rule, [isin], ap, expires)).fetchone()
    conn.execute("INSERT INTO audit_exception_event (event_ts, event_type, domain, rule_id, ref_event_id, actor) "
                 "VALUES (%s::date::timestamptz, 'APPROVE', 'p2_metrics', %s, %s, 'test')", (accepted, rule, gid))
    _accept_legacy(conn, isin, expires, rule, ap)


def _held_out(conn, count, isins):
    conn.execute("INSERT INTO audit_finding (run_id, domain, block, rule_id, rule_class, severity, group_key, evidence, distance, detected_at) "
                 "VALUES (%s, 'p2_metrics', 'BLOCK1', 'SNAPSHOT_HELD_OUT', 'STATISTICAL_ANOMALY', 'INFO', 'SNAPSHOT_HELD_OUT', "
                 "'held out', %s, %s)", (RUN, float(count), AUDITED))
    for isin in isins:
        conn.execute("INSERT INTO audit_finding_isin (run_id, domain, rule_id, group_key, isin) "
                     "VALUES (%s, 'p2_metrics', 'SNAPSHOT_HELD_OUT', 'SNAPSHOT_HELD_OUT', %s)", (RUN, isin))
    conn.commit()


def _refused_rows(conn):
    return conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTION_BLOCKED'").fetchall()


def _assert_refused(conn, rc, capsys, gate):
    out = capsys.readouterr().out
    assert rc == cli.RC_BLOCKED, out
    rows = _refused_rows(conn)
    assert len(rows) == 1 and f"[GATE:{gate}]" in rows[0][0], (rows, out)
    assert statuses(conn)[SCENARIO] == "DRAFT"
    assert conn.execute("SELECT COUNT(*) FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0] == 0


# ---------------- positive controls ----------------

def test_control_a_clean_world_promotes_and_the_anomaly_on_a_selected_fund_does_not_block(world, capsys):
    conn, _ = world
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc == cli.RC_OK, out
    assert statuses(conn)[SCENARIO] == "PRODUCTION" and "anomalias estadisticas ALARM" in out and "no bloquean" in out
    note = conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0]
    assert "audit post_test_p2" in note and "anomalies on scenario 1 (informational)" in note and "git test clean" in note


def test_control_a_universe_defect_covered_by_an_active_residual_promotes_and_is_in_the_signoff(world, capsys):
    conn, _ = world
    _hard_finding(conn, [OUTSIDE])
    _accept(conn, OUTSIDE, TODAY + timedelta(days=45))
    assert cli.main([SCENARIO]) == cli.RC_OK
    note = conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0]
    assert "covered by residual 1 ISINs (FND-0250" in note


def test_control_the_reasoned_override_with_a_ticket_promotes_a_defect_on_a_selected_fund_and_leaves_the_trace(world, capsys):
    conn, _ = world
    _hard_finding(conn, [FUNDS[1]])
    assert cli.main([SCENARIO, "--accept-alarms", "falso positivo del detector FND-0234", "--ap", "FND-0234"]) == cli.RC_OK
    note = conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0]
    assert "[OVERRIDE:DATA_SCENARIO] FND-0234: falso positivo del detector FND-0234" in note and "defects on scenario 1" in note


# ---------------- negative matrix: every case must refuse ----------------

def _nav(conn, isin, returns):
    """A monthly NAV path of `isin` ending last month, from a list of monthly returns."""
    nav, d = 100.0, TODAY.replace(day=1)
    months = []
    for _ in range(len(returns) + 1):
        d = (d - timedelta(days=1)).replace(day=1)
        months.append(d)
    for i, month in enumerate(reversed(months)):
        if i:
            nav *= 1.0 + returns[i - 1]
        conn.execute("INSERT INTO fund_nav_monthly (isin, date, nav) VALUES (%s, %s, %s)", (isin, month, nav))


PATH_A = [0.012, -0.034, 0.021, 0.008, -0.015, 0.027, 0.004, -0.022, 0.031, 0.011, -0.009, 0.018] * 3
PATH_B = [-0.011, 0.025, -0.004, 0.019, 0.002, -0.028, 0.014, 0.006, -0.017, 0.023, 0.009, -0.002] * 3


def test_two_holdings_of_one_fund_family_refuse_and_no_override_helps(world, capsys):
    conn, _ = world
    conn.execute("UPDATE fund_master SET fund_family_id = 'FAM_X' WHERE isin = ANY(%s)", (FUNDS[:2],))
    conn.commit()
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo suficientemente largo", "--ap", "FND-0446"])
    _assert_refused(conn, rc, capsys, "DUPLICATE_FUND")


def test_two_holdings_the_family_key_split_with_identical_returns_refuse(world, capsys):
    conn, _ = world
    conn.execute("UPDATE fund_master SET management_company = 'ACME AM', fund_family_id = isin WHERE isin = ANY(%s)", (FUNDS[:2],))
    for isin in FUNDS[:2]:
        _nav(conn, isin, PATH_A)
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "DUPLICATE_FUND")


def test_control_two_different_funds_of_one_manager_promote(world, capsys):
    conn, _ = world
    conn.execute("UPDATE fund_master SET management_company = 'ACME AM', fund_family_id = isin WHERE isin = ANY(%s)", (FUNDS[:2],))
    _nav(conn, FUNDS[0], PATH_A)
    _nav(conn, FUNDS[1], PATH_B)
    conn.commit()
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc == cli.RC_OK, out
    assert "0 par(es) de clases del mismo fondo" in out and statuses(conn)[SCENARIO] == "PRODUCTION"


def test_an_active_promotion_freeze_refuses_a_clean_draft_and_no_override_covers_it(world, capsys, monkeypatch):
    """FND-0492: a DRAFT every other gate passes is refused while shared.config.P3_PROMOTION_FREEZE is active, with or without --accept-alarms."""
    conn, _ = world
    import shared.config as cfg
    monkeypatch.setattr(cfg, "P3_PROMOTION_FREEZE", {"ap": "FND-0492", "since": "2000-01-01", "until": "2999-12-31", "reason": "R6 reading pending"})
    _assert_refused(conn, cli.main([SCENARIO, "--accept-alarms", "un motivo suficientemente largo", "--ap", "FND-0492"]), capsys, "PROMOTION_FREEZE")
    assert statuses(conn)[SCENARIO] == "DRAFT"


def test_report_seal_gate_refuses_an_unsealed_report_and_passes_a_sealed_one(world, capsys, monkeypatch, tmp_path):
    """FND-0492: with P3_REPORT_SEAL_GATE_ENABLED the scenario's newest report must verify MATCH against its seal."""
    conn, _ = world
    import shared.config as cfg
    from proyecto3.src import report_seal as rs
    monkeypatch.setattr(cfg, "P3_REPORT_SEAL_GATE_ENABLED", True)
    monkeypatch.setattr(cfg, "REPORT_DIRS", {**cfg.REPORT_DIRS, "p3": tmp_path})
    drafts = tmp_path / "borradores"
    drafts.mkdir()
    x = drafts / f"informe_cartera_20261208_{SCENARIO}.xlsx"
    x.write_bytes(b"PK workbook")
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "REPORT_ALTERED")               # UNSEALED: written before the seal
    rs.seal(x, SCENARIO)
    rc = cli.main([SCENARIO, "--dry-run"])
    out = capsys.readouterr().out
    assert rc == cli.RC_OK and "Sello del informe del escenario (T-REPORT-SEAL): MATCH" in out, out


def test_an_unreadable_duplicate_check_refuses(world, capsys):
    conn, _ = world
    conn.execute("DROP TABLE fund_nav_monthly")
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "DUPLICATE_FUND")


def test_a_hard_invariant_on_a_selected_fund_refuses(world, capsys):
    conn, _ = world
    _hard_finding(conn, [FUNDS[1], OUTSIDE])
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "DATA_SCENARIO")


def test_an_active_accepted_residual_on_a_selected_fund_refuses(world, capsys):
    conn, _ = world
    _hard_finding(conn, [FUNDS[2]], severity="INFO")           # persisted as a downgraded hard finding (A0)
    _accept(conn, FUNDS[2], TODAY + timedelta(days=60))
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "RESIDUAL_SCENARIO")


def test_a_residual_accepted_for_a_universe_fund_does_not_cover_it_once_the_fund_is_selected(world, capsys):
    """The scope change: the residual was fine while OUTSIDE was universe-only; the next DRAFT selects it."""
    conn, _ = world
    _hard_finding(conn, [OUTSIDE])
    _accept(conn, OUTSIDE, TODAY + timedelta(days=60))
    conn.execute("INSERT INTO portfolio_weights (scenario_id, isin, block, weight) VALUES (%s, %s, 'Equilibrada', 0.0)", (SCENARIO, OUTSIDE))
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "RESIDUAL_SCENARIO")


def test_an_expired_residual_on_a_universe_only_finding_refuses(world, capsys):
    conn, _ = world
    _hard_finding(conn, [OUTSIDE], severity="INFO")            # the audit ran while it was accepted; it lapsed since
    _accept(conn, OUTSIDE, TODAY - timedelta(days=1))
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "DATA_UNIVERSE")


def test_a_universe_only_hard_finding_without_a_residual_refuses_even_with_an_override(world, capsys):
    conn, _ = world
    _hard_finding(conn, [OUTSIDE])
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0250"])
    _assert_refused(conn, rc, capsys, "DATA_UNIVERSE")


def test_a_stale_input_in_the_freshness_gate_refuses(world, capsys):
    """Wiring only: the gate's own logic (e.g. the uniform-CALC_VERSION share) is covered by test_data_freshness*."""
    conn, state = world
    state["stale"] = ["metrics_calc_version_uniform"]
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "FRESHNESS")


def test_exposure_above_the_budget_refuses_and_no_override_helps(world, capsys):
    conn, _ = world
    conn.execute("UPDATE fund_master SET fund_currency = 'USD', asset_currency = 'USD' WHERE isin = ANY(%s)", (FUNDS[:3],))
    conn.commit()
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0250"])
    _assert_refused(conn, rc, capsys, "FX")


def test_declared_cash_above_the_cap_refuses_and_no_override_helps(world, capsys):
    conn, _ = world
    conn.execute("UPDATE portfolio_weights SET weight = 0.20 WHERE scenario_id = %s", (SCENARIO,))             # 0.80 + 0.20 declared
    conn.execute("UPDATE portfolio_scenarios SET notes = '{\"cash_weight\": 0.20}' WHERE scenario_id = %s", (SCENARIO,))
    conn.commit()
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0250"])
    _assert_refused(conn, rc, capsys, "CASH")


def test_an_audit_older_than_the_draft_build_refuses_and_no_override_helps(world, capsys):
    conn, _ = world
    conn.execute("UPDATE portfolio_scenarios SET built_at = %s WHERE scenario_id = %s", (AUDITED + timedelta(hours=1), SCENARIO))
    conn.commit()
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0251"])
    _assert_refused(conn, rc, capsys, "AUDIT_STALE")


def test_no_persisted_audit_at_all_refuses(world, capsys):
    conn, _ = world
    conn.execute("DELETE FROM audit_finding")
    conn.execute("DELETE FROM audit_run")
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "AUDIT_STALE")


def test_a_run_without_a_header_is_not_evidence(world, capsys):
    # FND-0261: findings persisted before control.audit_run existed (or by a crash) carry no completeness verdict
    conn, _ = world
    conn.execute("DELETE FROM audit_run")
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "AUDIT_STALE")


def test_governed_exceptions_on_a_consistent_history_promotes_and_the_note_names_the_grant(world, capsys, monkeypatch):
    # FND-0263 with AUDIT_EXCEPTION_EVENTS_ENABLED: a universe residual recorded as GRANT + APPROVE covers the defect, the gate trusts
    # the history, and the promotion note names the grant and the configuration hash
    import shared.config as cfg
    from shared.statistical_audit import persistence as ps
    monkeypatch.setattr(cfg, "AUDIT_EXCEPTION_EVENTS_ENABLED", True)
    conn, _ = world
    _hard_finding(conn, [OUTSIDE])
    gid = ps.grant_exception(conn, "p2_metrics", RULE, [OUTSIDE], "FND-0250", "a reason long enough", TODAY + timedelta(days=30), "ana")
    ps.approve_exception(conn, gid, "ana")
    rc = cli.main([SCENARIO])
    assert rc == cli.RC_OK, capsys.readouterr().out
    note = conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0]
    assert f"exceptions {gid}" in note and "config v1:" in note


def test_governed_exceptions_refuse_a_residual_written_behind_the_history(world, capsys, monkeypatch):
    import shared.config as cfg
    monkeypatch.setattr(cfg, "AUDIT_EXCEPTION_EVENTS_ENABLED", True)
    conn, _ = world
    _hard_finding(conn, [OUTSIDE])
    _accept_legacy(conn, OUTSIDE, TODAY + timedelta(days=30))                             # the legacy direct write: no event
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0251"])
    _assert_refused(conn, rc, capsys, "EXCEPTIONS")


# ---------------- FND-0265: the two-pillar orchestrator ----------------

def _identify_run(conn):
    """The evidence header carries code, configuration, catalogue and data manifest (what a post-FND-0263 --persist writes)."""
    conn.execute("UPDATE audit_run SET git_commit = 'abc1234', config_hash = 'v1:000000000000', catalog_version = 'cv', "
                 "manifest = '{\"calc_version\": \"20261011\"}'::jsonb WHERE run_id = %s", (RUN,))
    conn.commit()


def _orchestrator(monkeypatch, code_ok=True, code_gate=False, cost_gate=False):
    import shared.config as cfg
    import shared.governance.run_identity as ri
    monkeypatch.setattr(cfg, "GOVERNANCE_ORCHESTRATOR_ENABLED", True)
    monkeypatch.setattr(cfg, "CODE_INTEGRITY_GATE_ENABLED", code_gate)
    monkeypatch.setattr(cfg, "COST_DOMAIN_GATE_ENABLED", cost_gate)
    monkeypatch.setattr(ri, "code_integrity", lambda *a, **k: {"ok": code_ok, "detail": "clean" if code_ok else "1 modified tracked file(s)"})


def _note(conn):
    return conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0]


def test_shadow_mode_records_the_two_pillar_verdict_and_the_legacy_gate_decides(world, capsys):
    conn, _ = world                                                                       # switches OFF; header has no manifest
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc == cli.RC_OK, out
    assert "en sombra" in out and "two-pillar TECHNICAL=INCOMPLETE" in _note(conn)        # what it WOULD have said, on the record


def test_the_orchestrator_promotes_a_clean_scenario_with_an_identified_evidence_run(world, capsys, monkeypatch):
    conn, _ = world
    _identify_run(conn)
    _orchestrator(monkeypatch)
    rc = cli.main([SCENARIO])
    assert rc == cli.RC_OK, capsys.readouterr().out
    assert "two-pillar TECHNICAL=PASS DATA=PASS" in _note(conn) and "AUTHORISED" in _note(conn)


def test_the_orchestrator_refuses_an_evidence_run_that_does_not_identify_itself(world, capsys, monkeypatch):
    conn, _ = world
    _orchestrator(monkeypatch)
    _assert_refused(conn, cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0251"]), capsys, "MANIFEST")


def test_the_code_gate_refuses_modified_code_and_no_override_helps(world, capsys, monkeypatch):
    conn, _ = world
    _identify_run(conn)
    _orchestrator(monkeypatch, code_ok=False, code_gate=True)
    _assert_refused(conn, cli.main([SCENARIO, "--accept-alarms", "un motivo", "--ap", "FND-0251"]), capsys, "CODE")


def test_modified_code_only_warns_while_the_code_gate_is_off(world, capsys, monkeypatch):
    conn, _ = world
    _identify_run(conn)
    _orchestrator(monkeypatch, code_ok=False, code_gate=False)
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc == cli.RC_OK and "[GATE:CODE]" in out and "sombra" in out


def test_the_cost_gate_refuses_without_cost_evidence(world, capsys, monkeypatch):
    conn, _ = world
    _identify_run(conn)
    _orchestrator(monkeypatch, cost_gate=True)
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "COST")


def test_the_orchestrator_refuses_a_weight_sum_the_legacy_tolerance_would_let_through(world, capsys, monkeypatch):
    conn, _ = world
    _identify_run(conn)
    _orchestrator(monkeypatch)
    conn.execute("UPDATE portfolio_weights SET weight = 0.2499 WHERE scenario_id = %s AND isin = %s", (SCENARIO, FUNDS[0]))   # sum 0.9999
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "WEIGHTS")


def test_an_incomplete_full_run_is_not_evidence_and_the_refusal_says_why(world, capsys):
    conn, _ = world
    conn.execute("UPDATE audit_run SET status = 'INCOMPLETE' WHERE run_id = %s", (RUN,))
    conn.commit()
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc != 0 and "[GATE:AUDIT_STALE]" in out and "INCOMPLETE" in out


def test_a_selected_fund_held_out_of_the_audit_refuses(world, capsys):
    conn, _ = world
    _held_out(conn, 2, [FUNDS[3], OUTSIDE])
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "DATA_COVERAGE")


def test_a_held_out_count_that_the_persisted_detail_does_not_match_refuses_as_unknown_not_per_fund(world, capsys):
    conn, _ = world
    _held_out(conn, 51, [])                                      # an audit persisted before the detail existed
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc == cli.RC_BLOCKED and "DESCONOCIDA" in out and "51" in out and FUNDS[0] not in out.split("NO PROMOVIBLE")[1]
    assert len(_refused_rows(conn)) == 1 and statuses(conn)[SCENARIO] == "DRAFT"


def test_a_selected_fund_that_left_the_audited_universe_refuses(world, capsys):
    conn, _ = world
    conn.execute("UPDATE fund_master SET in_current_universe = 0 WHERE isin = %s", (FUNDS[0],))
    conn.commit()
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "DATA_COVERAGE")


def test_an_override_without_a_ticket_refuses(world, capsys):
    conn, _ = world
    _hard_finding(conn, [FUNDS[1]])
    rc = cli.main([SCENARIO, "--accept-alarms", "un motivo sin ticket"])
    out = capsys.readouterr().out
    assert rc == cli.RC_BLOCKED and "[GATE:OVERRIDE_AP]" in out
    assert len(_refused_rows(conn)) == 1 and statuses(conn)[SCENARIO] == "DRAFT"


def test_a_dry_run_of_a_refusal_writes_nothing(world, capsys):
    conn, _ = world
    _hard_finding(conn, [FUNDS[1]])
    assert cli.main([SCENARIO, "--dry-run"]) == cli.RC_BLOCKED
    assert _refused_rows(conn) == [] and statuses(conn)[SCENARIO] == "DRAFT"


# ---------------- FND-0289: the PRODUCTION alarm watch ----------------

PROD = "legacy_b"


def _watch(conn, monkeypatch, *, enabled=True, prod_weight=0.20, rule="DD_CAT_P03", metric="max_dd", window="rolling_1y", table=True):
    """legacy_b becomes PRODUCTION holding FUNDS[0] at `prod_weight` (the DRAFT holds it at 0.25); one ALARM row on it."""
    import shared.config as cfg
    monkeypatch.setattr(cfg, "ALARM_WATCH_GATE_ENABLED", enabled)
    conn.execute("UPDATE portfolio_scenarios SET status = 'ARCHIVED' WHERE status = 'PRODUCTION'")
    conn.execute("UPDATE portfolio_scenarios SET status = 'PRODUCTION' WHERE scenario_id = %s", (PROD,))
    conn.execute("INSERT INTO portfolio_weights (scenario_id, isin, block, weight) VALUES (%s, %s, 'Equilibrada', %s)",
                 (PROD, FUNDS[0], prod_weight))
    if table:
        conn.execute("CREATE TABLE fund_metric_alerts (LIKE gold.fund_metric_alerts INCLUDING ALL)")
        conn.execute("INSERT INTO fund_metric_alerts (isin, metric, window_label, level, rule_code, value, reference_value) "
                     "VALUES (%s, %s, %s, 'ALARM', %s, -0.08, -0.07)", (FUNDS[0], metric, window, rule))
    conn.commit()


def test_a_watched_fund_that_gains_weight_refuses(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch)
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "ALARM_WATCH")


def test_the_alarm_watch_override_with_a_ticket_promotes_and_leaves_the_trace(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch)
    assert cli.main([SCENARIO, "--accept-alarms", "peso decidido por el owner", "--ap", "FND-0289"]) == cli.RC_OK
    note = conn.execute("SELECT message FROM ingestion_log WHERE step = 'P3_SCENARIO_PROMOTED'").fetchone()[0]
    assert "[OVERRIDE:ALARM_WATCH] FND-0289: peso decidido por el owner" in note


def test_a_watched_fund_held_at_its_weight_promotes(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch, prod_weight=0.25)
    assert cli.main([SCENARIO]) == cli.RC_OK, capsys.readouterr().out


def test_an_alarm_row_under_a_legacy_metric_name_is_not_watched(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch, metric="roll_max_dd")                 # the 2026-08-14 rows nobody rewrites
    assert cli.main([SCENARIO]) == cli.RC_OK, capsys.readouterr().out


def test_an_unwatched_rule_is_not_watched(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch, rule="RET_CAT_P05", metric="return_ann", window="rolling_3y")
    assert cli.main([SCENARIO]) == cli.RC_OK, capsys.readouterr().out


def test_with_the_switch_off_the_watch_is_shown_in_shadow_and_never_blocks(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch, enabled=False)
    rc = cli.main([SCENARIO])
    out = capsys.readouterr().out
    assert rc == cli.RC_OK and "sombra" in out and "<< SUBE" in out


def test_unreadable_alerts_refuse_with_the_switch_on(world, capsys, monkeypatch):
    conn, _ = world
    _watch(conn, monkeypatch, table=False)
    _assert_refused(conn, cli.main([SCENARIO]), capsys, "ALARM_WATCH")
