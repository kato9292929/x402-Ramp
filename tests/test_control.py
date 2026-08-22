"""4. 統制エンジン: 境界値 / 判定順 / blocked は累計非加算。"""
from __future__ import annotations

from decimal import Decimal

from conftest import make_event

from x402_ramp.config import PerTxRules, Rules
from x402_ramp.control import RULE_CATEGORY, RULE_COST_CENTER, RULE_PER_TX, ControlEngine
from x402_ramp.models import ControlStatus, ViolationMode


def engine(**kwargs) -> ControlEngine:
    rules = Rules(
        per_tx=PerTxRules(default_max=Decimal("1.00"), overrides={"compute": Decimal("5.00")}),
        category_monthly={"data": Decimal("200.00"), "search": Decimal("50.00"), "compute": Decimal("500.00")},
        cost_center_monthly={"research": Decimal("300.00"), "ops": Decimal("150.00")},
        mode=ViolationMode.BLOCK,
    )
    return ControlEngine(rules=rules, **kwargs)


def test_per_tx_boundary_ok_and_over_blocked():
    eng = engine()
    assert eng.evaluate(make_event("a", amount="1.00")).status is ControlStatus.OK
    decision = eng.evaluate(make_event("b", amount="1.01"))
    assert decision.status is ControlStatus.BLOCKED
    assert decision.rule == RULE_PER_TX


def test_per_tx_category_override_wins():
    eng = engine()
    assert eng.evaluate(make_event("a", amount="5.00", category="compute", cost_center="ops")).status is ControlStatus.OK
    assert eng.evaluate(make_event("b", amount="5.01", category="compute", cost_center="ops")).status is ControlStatus.BLOCKED
    # override が無い category には default_max が効く
    assert eng.evaluate(make_event("c", amount="1.01", category="data")).rule == RULE_PER_TX


def test_cost_center_monthly_boundary():
    eng = engine()
    for i in range(30):
        assert eng.evaluate(make_event(f"ok{i}", amount="5.00", category="compute", cost_center="ops")).status is ControlStatus.OK
    assert eng.cost_center_total("2026-07", "ops") == Decimal("150.00")
    decision = eng.evaluate(make_event("over", amount="5.00", category="compute", cost_center="ops"))
    assert decision.status is ControlStatus.BLOCKED
    assert decision.rule == RULE_COST_CENTER


def test_category_monthly_boundary():
    eng = engine()
    for i in range(50):
        assert eng.evaluate(make_event(f"ok{i}", amount="1.00", category="search", cost_center="growth")).status is ControlStatus.OK
    assert eng.category_total("2026-07", "search") == Decimal("50.00")
    decision = eng.evaluate(make_event("over", amount="1.00", category="search", cost_center="growth"))
    assert decision.status is ControlStatus.BLOCKED
    assert decision.rule == RULE_CATEGORY


def test_evaluation_order_is_per_tx_then_cost_center_then_category():
    eng = engine()
    # per_tx 超過は、他の上限にも触れていても per_tx で止まる
    assert eng.evaluate(make_event("x", amount="9.99", category="compute", cost_center="ops")).rule == RULE_PER_TX
    # cost_center を先に使い切る（ops=150 / compute カテゴリ上限=500 はまだ余裕）
    for i in range(30):
        eng.evaluate(make_event(f"ops{i}", amount="5.00", category="compute", cost_center="ops"))
    assert eng.evaluate(make_event("y", amount="5.00", category="compute", cost_center="ops")).rule == RULE_COST_CENTER
    # cost_center に上限が無いなら category で止まる
    for i in range(50):
        eng.evaluate(make_event(f"g{i}", amount="1.00", category="search", cost_center="growth"))
    assert eng.evaluate(make_event("z", amount="1.00", category="search", cost_center="growth")).rule == RULE_CATEGORY


def test_blocked_does_not_accumulate():
    eng = engine()
    eng.evaluate(make_event("ok", amount="1.00", category="data", cost_center="research"))
    eng.evaluate(make_event("ng", amount="1.01", category="data", cost_center="research"))
    assert eng.category_total("2026-07", "data") == Decimal("1.00")
    assert eng.cost_center_total("2026-07", "research") == Decimal("1.00")


def test_flag_mode_records_violation_and_accumulates():
    eng = engine(mode=ViolationMode.FLAG)
    decision = eng.evaluate(make_event("ng", amount="1.01", category="data", cost_center="research"))
    assert decision.status is ControlStatus.FLAGGED
    assert decision.rule == RULE_PER_TX
    # 事後監査モードでは決済自体は成立しているので累計に乗る
    assert eng.category_total("2026-07", "data") == Decimal("1.01")


def test_monthly_counters_reset_on_utc_month_boundary():
    eng = engine()
    for i in range(30):
        eng.evaluate(make_event(f"jun{i}", amount="5.00", category="compute", cost_center="ops",
                                ts="2026-06-30T23:59:59Z"))
    assert eng.cost_center_total("2026-06", "ops") == Decimal("150.00")
    july = eng.evaluate(make_event("jul", amount="5.00", category="compute", cost_center="ops",
                                   ts="2026-07-01T00:00:00Z"))
    assert july.status is ControlStatus.OK
    assert eng.cost_center_total("2026-07", "ops") == Decimal("5.00")


def test_scopes_without_configured_limit_are_unbounded():
    eng = engine()
    for i in range(500):
        assert eng.evaluate(make_event(f"u{i}", amount="1.00", category="uncategorized",
                                       cost_center="unassigned")).status is ControlStatus.OK


def test_no_commit_does_not_mutate_usage():
    eng = engine()
    eng.evaluate(make_event("a", amount="1.00"), commit=False)
    assert eng.category_total("2026-07", "data") == Decimal("0")
