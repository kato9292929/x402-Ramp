"""5. 事前ブロックのラッパー境界: blocked のとき mock_sign が呼ばれない。"""
from __future__ import annotations

from decimal import Decimal

import pytest
from conftest import make_event
from test_control import engine

from x402_ramp.models import ControlStatus, ViolationMode
from x402_ramp.wrapper import MockSigner, PaymentBlocked, X402PaymentWrapper


def test_blocked_payment_never_reaches_the_signer():
    signer = MockSigner()
    wrapper = X402PaymentWrapper(engine=engine(), sign_fn=signer)
    result = wrapper.pay(make_event("ng", amount="1.01"))
    assert result.decision.status is ControlStatus.BLOCKED
    assert result.signature is None and result.signed is False
    assert signer.call_count == 0
    assert signer.calls == []


def test_allowed_payment_is_signed_once():
    signer = MockSigner()
    wrapper = X402PaymentWrapper(engine=engine(), sign_fn=signer)
    result = wrapper.pay(make_event("ok", amount="1.00"))
    assert result.signed and result.signature.endswith("ok")
    assert signer.call_count == 1


def test_signer_call_count_matches_allowed_events_only():
    signer = MockSigner()
    wrapper = X402PaymentWrapper(engine=engine(), sign_fn=signer)
    amounts = ["1.00", "1.01", "0.50", "2.00", "0.25"]
    for i, amount in enumerate(amounts):
        wrapper.pay(make_event(f"e{i}", amount=amount))
    assert signer.call_count == 3
    assert signer.calls == ["e0", "e2", "e4"]


def test_raise_on_block_option():
    signer = MockSigner()
    wrapper = X402PaymentWrapper(engine=engine(), sign_fn=signer)
    with pytest.raises(PaymentBlocked):
        wrapper.pay(make_event("ng", amount="1.01"), raise_on_block=True)
    assert signer.call_count == 0


def test_flag_mode_still_signs_but_records_violation():
    signer = MockSigner()
    wrapper = X402PaymentWrapper(engine=engine(mode=ViolationMode.FLAG), sign_fn=signer)
    result = wrapper.pay(make_event("ng", amount="1.01"))
    assert result.decision.status is ControlStatus.FLAGGED
    assert signer.call_count == 1


def test_blocked_amount_is_not_consumed_by_later_payments():
    signer = MockSigner()
    eng = engine()
    wrapper = X402PaymentWrapper(engine=eng, sign_fn=signer)
    wrapper.pay(make_event("ng", amount="5.01", category="compute", cost_center="ops"))
    wrapper.pay(make_event("ok", amount="5.00", category="compute", cost_center="ops"))
    assert eng.cost_center_total("2026-07", "ops") == Decimal("5.00")
    assert signer.call_count == 1
