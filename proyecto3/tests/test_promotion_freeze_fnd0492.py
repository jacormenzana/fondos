"""
proyecto3/tests/test_promotion_freeze_fnd0492.py -- the owner's promotion freeze (FND-0492, P3 report audit plan item 0.4).

`scenario_lifecycle.promotion_freeze_verdict` reads shared.config.P3_PROMOTION_FREEZE: active between since and until (inclusive) it is the
blocker text of GATE_PROMOTION_FREEZE, a hard gate no override covers; a malformed entry refuses (fail closed); from `warn_days` before
`until`, and after it lapses, it only warns. Pure: no DB.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from proyecto3.src import scenario_lifecycle as lc
from shared import config
from shared.statistical_audit.gating import AuditScope

FREEZE = {"ap": "FND-0492", "since": "2026-12-12", "until": "2027-05-31", "reason": "R6 reading pending"}


def _verdict(**over):
    base = dict(status="DRAFT", n_funds=30, weight_sum=1.0, stale_checks=[], exposure_non_eur=0.2, budget=0.3,
                audit=AuditScope(run_id="run1", run_ts=datetime(2026, 12, 12, 12, tzinfo=timezone.utc)),
                built_at=datetime(2026, 12, 12, 11, tzinfo=timezone.utc), ap_exists=True)
    base.update(over)
    return lc.evaluate_promotion(**base)


def test_no_entry_is_no_freeze():
    assert lc.promotion_freeze_verdict({}, date(2026, 12, 12), 14) == (None, [])
    assert lc.promotion_freeze_verdict(None, date(2026, 12, 12), 14) == (None, [])


def test_active_between_since_and_until_inclusive():
    for day in (date(2026, 12, 12), date(2027, 3, 1), date(2027, 5, 31)):
        blocker, _ = lc.promotion_freeze_verdict(FREEZE, day, 14)
        assert blocker and "FND-0492" in blocker, day
    assert lc.promotion_freeze_verdict(FREEZE, date(2026, 12, 11), 14)[0] is None


def test_warns_from_warn_days_before_until_and_after_it_lapses():
    assert lc.promotion_freeze_verdict(FREEZE, date(2027, 5, 16), 14)[1] == []
    blocker, warnings = lc.promotion_freeze_verdict(FREEZE, date(2027, 5, 17), 14)
    assert blocker and len(warnings) == 1 and "14 dias" in warnings[0]
    blocker, warnings = lc.promotion_freeze_verdict(FREEZE, date(2027, 6, 1), 14)
    assert blocker is None and len(warnings) == 1 and "VENCIO" in warnings[0]


def test_a_malformed_entry_refuses():
    for bad in ({**FREEZE, "ap": "R6"}, {**FREEZE, "until": "2027-13-01"}, {**FREEZE, "since": "2027-06-01"}, {"reason": "x"}):
        blocker, _ = lc.promotion_freeze_verdict(bad, date(2026, 12, 12), 14)
        assert blocker and "mal formado" in blocker, bad


def test_the_gate_is_hard_and_no_override_covers_it():
    blocker, _ = lc.promotion_freeze_verdict(FREEZE, date(2026, 12, 12), 14)
    out = _verdict(promotion_freeze=blocker, accept_alarms="porque si", accept_ap="FND-0492")
    assert any(b.startswith(f"[GATE:{lc.GATE_PROMOTION_FREEZE}]") for b in out.blockers)
    assert lc.GATE_PROMOTION_FREEZE not in lc.OVERRIDABLE_GATES
    assert not any(code == lc.GATE_PROMOTION_FREEZE for code, _ in out.overridden)


def test_no_freeze_adds_no_blocker():
    assert not any("PROMOTION_FREEZE" in b for b in _verdict(promotion_freeze=None).blockers)


def test_the_live_entry_is_well_formed_and_active_today_until_lifted():
    """The shipped entry parses; while it is listed with until in the future it refuses (lifting = deleting the entry, plan Phase 3 step 5)."""
    entry = config.P3_PROMOTION_FREEZE
    if not entry:
        return
    blocker, _ = lc.promotion_freeze_verdict(entry, date.fromisoformat(entry["since"]), config.P3_PROMOTION_FREEZE_WARN_DAYS)
    assert blocker and "mal formado" not in blocker
