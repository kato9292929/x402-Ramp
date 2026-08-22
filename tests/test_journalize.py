"""3. 仕訳生成: 借方合計=貸方合計 / memo 定型 / tx_ref 継承。"""
from __future__ import annotations

from decimal import Decimal

import pytest
from conftest import make_event

from x402_ramp.journalize import assert_balanced, journalize, journalize_event, totals_by_side
from x402_ramp.models import ControlStatus, Side


def test_two_lines_per_event_and_balanced(config):
    event = make_event(amount="0.25")
    lines = journalize_event(event, config)
    assert [l.side for l in lines] == [Side.DEBIT, Side.CREDIT]
    assert [l.line_id for l in lines] == [f"{event.event_id}-D", f"{event.event_id}-C"]
    totals = totals_by_side(lines)
    assert totals[Side.DEBIT] == totals[Side.CREDIT] == Decimal("0.25")


def test_debit_is_expense_account_credit_is_usdc(config):
    lines = journalize_event(make_event(), config)
    debit, credit = lines
    assert debit.account == "5210"
    assert credit.account == config.accounts.credit_account
    assert debit.cost_center == credit.cost_center == "research"


def test_memo_and_tx_ref(config):
    event = make_event(tx_ref="0xabc")
    for line in journalize_event(event, config):
        assert line.memo == (
            "acme-data-api https://example.test/v1/thing via facilitator.x402.example"
        )
        assert line.tx_ref == "0xabc"
        assert line.control_status is ControlStatus.OK


def test_all_events_balance(config):
    events = [make_event(f"ev{i}", amount=amt) for i, amt in enumerate(["0.01", "1.00", "5.00", "0.335"])]
    lines = journalize(events, config)
    assert len(lines) == 2 * len(events)
    totals = totals_by_side(lines)
    assert totals[Side.DEBIT] == totals[Side.CREDIT] == Decimal("6.345")


def test_unbalanced_lines_raise(config):
    lines = journalize_event(make_event(), config)
    broken = [lines[0], lines[1].model_copy(update={"amount": Decimal("9.99")})]
    with pytest.raises(ValueError):
        assert_balanced(broken)
