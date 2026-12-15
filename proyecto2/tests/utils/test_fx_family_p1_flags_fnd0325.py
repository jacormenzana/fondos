# proyecto2/tests/utils/test_fx_family_p1_flags_fnd0325.py
"""FND-0325 (2026-12-12): the three P1 switches that change Asset_Currency / Hedging_Policy are P2 bundle flags of the fx family.

P2's cache key reads NAV, IPC, versions and the enabled bundle flags, never fund_master: without this the stored fx_contribution_ann (currency_factor
reads both attributes) would keep the old attributes after the owner's flip, and P3's fx_view_canary would refuse the build. OFF = no hash changes."""
from shared import config
from src.utils.family_versions import ALL_FAMILIES, current_family_hashes, flag_families

P1_FX_FLAGS = ("ASSET_CURRENCY_CLASS_TAIL_ENABLED", "ASSET_CURRENCY_FACTSHEET_ENABLED", "HEDGING_CLASS_TOKEN_ENABLED",
               "ASSET_CURRENCY_FACTSHEET_COHERENCE_ENABLED", "ASSET_CURRENCY_FACTSHEET_NULL_POLICY_ENABLED")   # + FND-0325 fixes (a), (b) of 2026-12-15


def test_the_p1_fx_switches_are_bundle_flags_of_the_fx_family_only():
    for flag in P1_FX_FLAGS:
        assert flag in config.P2_BUNDLE_FLAGS
        assert flag_families(flag) == ("fx",)


def test_off_changes_no_hash_and_on_stales_only_the_fx_family():
    base = current_family_hashes("fp", "v1", "20261208", flags_on=("SHARPE_RF_PERIOD_MEAN_ENABLED",))
    on = current_family_hashes("fp", "v1", "20261208", flags_on=("SHARPE_RF_PERIOD_MEAN_ENABLED",) + P1_FX_FLAGS)
    assert {f for f in ALL_FAMILIES if base[f] != on[f]} == {"fx"}
