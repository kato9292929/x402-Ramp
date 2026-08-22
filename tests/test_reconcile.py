"""7. 月次突合: 借方合計との一致 / 消化率 / 違反件数。"""
from __future__ import annotations

from decimal import Decimal

from conftest import make_event

from x402_ramp.control import ControlEngine, apply_decisions
from x402_ramp.journalize import journalize
from x402_ramp.models import Side
from x402_ramp.reconcile import reconcile
from test_control import engine as build_engine


def build(config, events, eng: ControlEngine | None = None):
    eng = eng or build_engine()
    lines = journalize(events, config)
    decisions = eng.evaluate_all(events)
    return apply_decisions(lines, decisions)


def test_category_totals_match_journal_debits(config):
    events = [
        make_event("a", amount="0.25", category="data", cost_center="research"),
        make_event("b", amount="1.00", category="data", cost_center="research"),
        make_event("c", amount="0.50", category="search", cost_center="growth"),
    ]
    lines = build(config, events)
    report = reconcile(lines, config)
    debit_by_category: dict[str, Decimal] = {}
    for line in lines:
        if line.side is Side.DEBIT:
            debit_by_category[line.category] = debit_by_category.get(line.category, Decimal("0")) + line.amount
    for (month, key), bucket in report.by_scope("category").items():
        assert bucket.debit_total == debit_by_category[key]


def test_utilization_is_usage_over_limit(config):
    events = [make_event(f"e{i}", amount="1.00", category="search", cost_center="growth") for i in range(25)]
    report = reconcile(build(config, events), config)
    bucket = report.by_scope("category")[("2026-07", "search")]
    assert bucket.settled == Decimal("25.00")
    assert bucket.limit == Decimal("50.00")
    assert bucket.utilization == Decimal("0.5000")


def test_blocked_is_counted_as_violation_and_excluded_from_utilization(config):
    events = [
        make_event("ok", amount="1.00", category="data", cost_center="research"),
        make_event("ng", amount="1.01", category="data", cost_center="research"),
    ]
    lines = build(config, events)
    report = reconcile(lines, config)
    bucket = report.by_scope("category")[("2026-07", "data")]
    assert bucket.violations == 1
    assert bucket.blocked == Decimal("1.01")
    assert bucket.settled == Decimal("1.00")
    # debit_total は仕訳の借方合計と一致する（blocked も含む）
    assert bucket.debit_total == Decimal("2.01")


def test_months_are_reported_separately(config):
    events = [
        make_event("jun", amount="0.50", ts="2026-06-30T23:59:59Z"),
        make_event("jul", amount="0.75", ts="2026-07-01T00:00:00Z"),
    ]
    report = reconcile(build(config, events), config)
    by_cc = report.by_scope("cost_center")
    assert by_cc[("2026-06", "research")].settled == Decimal("0.50")
    assert by_cc[("2026-07", "research")].settled == Decimal("0.75")


def test_agent_and_vendor_scopes_are_present(config):
    report = reconcile(build(config, [make_event("a", amount="0.25")]), config)
    assert ("2026-07", "agent-research-01") in report.by_scope("agent")
    assert ("2026-07", "acme-data-api") in report.by_scope("vendor")
