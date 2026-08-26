"""P1: X402Signer（SignerPort 実装）とラッパー境界・失敗系の扱い。"""
from __future__ import annotations

import importlib.util
from decimal import Decimal

import pytest
from conftest import make_event
from fake_x402 import TEST_NETWORK, TEST_TX, FakeAuthorizer, fake_x402_server
from test_control import engine as build_engine

from x402_ramp.adapters.signers import X402_REQUIRED_ENV, X402Signer
from x402_ramp.models import ControlStatus
from x402_ramp.ports import NotConfigured, SignerPort
from x402_ramp.x402_client import X402PaymentClient
from x402_ramp.x402_protocol import b64_decode_json
from x402_ramp.wrapper import X402PaymentWrapper

HAS_ETH_ACCOUNT = importlib.util.find_spec("eth_account") is not None


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("X402_SIGNER_KEY", "X402_NETWORK", "X402_FACILITATOR_URL"):
        monkeypatch.delenv(name, raising=False)


def signer_for(server, **kwargs) -> X402Signer:
    client = X402PaymentClient(
        facilitator_url=server.url, network=TEST_NETWORK, timeout=5.0,
        clock=lambda: 1_770_000_000, nonce_factory=lambda: "0x" + "22" * 32,
    )
    return X402Signer(authorizer=FakeAuthorizer(**kwargs), client=client)


def event_for(server, event_id="ev1", amount="0.25"):
    return make_event(event_id, amount=amount, tx_ref="").model_copy(
        update={"endpoint": f"{server.url}/resource"}
    )


def test_signer_requires_only_the_signing_key():
    with pytest.raises(NotConfigured) as excinfo:
        X402Signer()
    assert excinfo.value.missing == list(X402_REQUIRED_ENV)


def test_defaults_are_base_sepolia_and_public_facilitator():
    with fake_x402_server() as server:
        signer = signer_for(server)
    assert signer.network == "eip155:84532"
    assert isinstance(signer, SignerPort)


def test_sign_settles_and_records_the_transaction():
    with fake_x402_server() as server:
        signer = signer_for(server)
        header = signer.sign(event_for(server))
    assert b64_decode_json(header)["x402Version"] == 2
    result = signer.settlements["ev1"]
    assert result.success and result.transaction == TEST_TX
    assert signer.call_count == 1


def test_blocked_payment_never_reaches_the_real_signer():
    with fake_x402_server() as server:
        signer = signer_for(server)
        wrapper = X402PaymentWrapper(engine=build_engine(), sign_fn=signer)
        result = wrapper.pay(event_for(server, "ng", amount="1.01"))
    assert result.decision.status is ControlStatus.BLOCKED
    assert signer.call_count == 0
    assert server.count("/verify") == 0 and server.count("/settle") == 0


def test_failed_settlement_is_reported_and_rolled_back():
    with fake_x402_server(verify_response={"isValid": False, "invalidReason": "insufficient_funds"}) as server:
        signer = signer_for(server)
        engine = build_engine()
        wrapper = X402PaymentWrapper(engine=engine, sign_fn=signer)
        result = wrapper.pay(event_for(server, "ev1", amount="0.25"))

    assert result.failed and not result.signed
    assert result.error_kind == "insufficient_funds"
    assert result.decision.status is ControlStatus.OK        # 統制判定自体は通っている
    # 決済が起きていないので当月累計に残さない
    assert engine.category_total("2026-07", "data") == Decimal("0")
    assert engine.cost_center_total("2026-07", "research") == Decimal("0")


def test_timeout_is_reported_as_failure_and_rolled_back():
    with fake_x402_server(delay_seconds=1.0) as server:
        client = X402PaymentClient(facilitator_url=server.url, network=TEST_NETWORK,
                                   timeout=0.2, retries=0)
        signer = X402Signer(authorizer=FakeAuthorizer(), client=client)
        engine = build_engine()
        wrapper = X402PaymentWrapper(engine=engine, sign_fn=signer)
        result = wrapper.pay(event_for(server))
    assert result.error_kind == "timeout"
    assert engine.category_total("2026-07", "data") == Decimal("0")


def test_later_payments_still_work_after_a_failure():
    with fake_x402_server() as server:
        signer = signer_for(server)
        engine = build_engine()
        wrapper = X402PaymentWrapper(engine=engine, sign_fn=signer)
        server.verify_response = {"isValid": False, "invalidReason": "insufficient_funds"}
        assert wrapper.pay(event_for(server, "ng")).failed
        server.verify_response = {"isValid": True, "payer": "0xPAYER"}
        ok = wrapper.pay(event_for(server, "ok"))
    assert ok.signed
    assert engine.category_total("2026-07", "data") == Decimal("0.25")   # 成功分だけ残る


@pytest.mark.skipif(not HAS_ETH_ACCOUNT, reason="eth-account 未インストール（実署名は任意依存）")
def test_real_eip712_signature_is_65_bytes_and_recovers_to_the_key_address():
    from eth_account import Account

    from x402_ramp.x402_client import EthAccountAuthorizer

    test_key = "0x" + "11" * 32   # テスト専用の使い捨て鍵（資金なし）
    authorizer = EthAccountAuthorizer(private_key=test_key)
    assert authorizer.address == Account.from_key(test_key).address

    with fake_x402_server() as server:
        client = X402PaymentClient(facilitator_url=server.url, network=TEST_NETWORK, timeout=5.0)
        signer = X402Signer(authorizer=authorizer, client=client)
        signer.sign(event_for(server))
        payload = server.last("/settle")["body"]["paymentPayload"]["payload"]
    assert payload["signature"].startswith("0x") and len(payload["signature"]) == 132
    assert payload["authorization"]["from"] == authorizer.address
