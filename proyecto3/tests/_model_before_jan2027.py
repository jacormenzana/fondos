"""A fixture for the P3 test modules that test one mechanism on synthetic funds. It lives here and not in conftest.py because it reads shared/config.py: a conftest that does makes
every configuration change count as a change of the test infrastructure, and the impact selector then always asks for the full suite (tests/test_test_impact_real_tree.py)."""
import pytest


@pytest.fixture(scope="module")
def model_before_jan2027():
    """The P3 model settings in force until the owner's switch order of 2026-12-13 (doc/decisiones/D5_STOP_REDESIGN.md section 6). A module that tests one P3 mechanism on
    synthetic funds (no fees frame, no duplicate map, hand-computed weights) imports it and asks for it with `pytestmark = pytest.mark.usefixtures("model_before_jan2027")`, so its expected
    values do not move when the owner changes the shipped model. The shipped values themselves are asserted in proyecto3/tests/test_shipped_model_jan2027.py.
    Module scope: it must be in effect before the module-scoped fixtures that run the engine. DEFAULT_CONSTRAINTS is one frozen instance bound as a default argument in
    several modules, so its field is set on the instance and put back."""
    from proyecto3.src.portfolio_engine import DEFAULT_CONSTRAINTS
    from shared import config
    values = {"P3_FEE_AWARE_CLASS_ENABLED": False, "P3_CLASS_ACCESS_ENABLED": False, "P3_EXIT_TERMS_ENABLED": False, "P3_MANAGER_RULE": "legacy",
              "P3_CREDIT_DEFAULT_AS_HY": "off"}                     # credit option (ii), owner ruling 2026-12-21 (FND-0438): off = the model before it
    rule = DEFAULT_CONSTRAINTS.manager_rule
    with pytest.MonkeyPatch.context() as mp:
        for name, value in values.items():
            mp.setattr(config, name, value)
        object.__setattr__(DEFAULT_CONSTRAINTS, "manager_rule", "legacy")
        try:
            yield
        finally:
            object.__setattr__(DEFAULT_CONSTRAINTS, "manager_rule", rule)
