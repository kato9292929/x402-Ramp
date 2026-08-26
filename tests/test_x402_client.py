"""P1: 決済クライアント（署名 -> /verify -> /settle）と失敗系の分類。

公開 testnet facilitator に到達できない環境でも回るよう、同じ HTTP 契約の
ローカル偽 facilitator に対してテストする。実鍵は使わない。
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from conftest import make_event
from fake_x402 import TEST_NETWORK, TEST_TX, FakeAuthorizer, fake_x402_server

from x402_ramp.x402_client import (
    SettlementErrorKind,
    X402PaymentClient,
    X402PaymentError,
)
from x402_ramp.x402_protocol import b64_decode_json


def client_for(server, **kwargs) -> X402PaymentClient:
    return X402PaymentClient(
        facilitator_url=server.url,
        network=TEST_NETWORK,
        timeout=kwargs.pop("timeout", 5.0),
        retries=kwargs.pop("retries", 1),
        clock=lambda: 1_770_000_000,
        nonce_factory=lambda: "0x" + "11" * 32,
        **kwargs,
    )


def test_happy_path_returns_tx_hash_and_sends_spec_shaped_requests():
    with fake_x402_server() as server:
        client = client_for(server)
        authorizer = FakeAuthorizer()
        event = make_event("ev1", amount="0.25")
        event = event.model_copy(update={"endpoint": f"{server.url}/resource"})

        result = client.pay(event, authorizer)

        assert result.success and result.transaction == TEST_TX
        assert result.network == TEST_NETWORK
        assert server.count("/verify") == 1 and server.count("/settle") == 1

        body = server.last("/settle")["body"]
        assert body["x402Version"] == 2
        payload = body["paymentPayload"]
        assert payload["accepted"]["network"] == TEST_NETWORK
        auth = payload["payload"]["authorization"]
        assert auth == {
            "from": authorizer.address,
            "to": body["paymentRequirements"]["payTo"],
            "value": "250000",
            "validAfter": "1769999999",
            "validBefore": "1770000300",
            "nonce": "0x" + "11" * 32,
        }
        # PAYMENT-SIGNATURE ヘッダとして復元できる
        assert b64_decode_json(result.payment_header)["payload"]["signature"] == authorizer.signature


def test_fetch_requirements_reads_402_header():
    with fake_x402_server(required_amount="5000000") as server:
        requirements = client_for(server).fetch_requirements(f"{server.url}/resource")
        assert requirements.amount == "5000000" and requirements.scheme == "exact"


def test_non_402_response_is_a_protocol_error():
    with fake_x402_server(resource_status=200) as server:
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server).fetch_requirements(f"{server.url}/resource")
    assert excinfo.value.kind is SettlementErrorKind.PROTOCOL


def test_amount_mismatch_is_refused_before_signing():
    with fake_x402_server(required_amount="999999") as server:
        authorizer = FakeAuthorizer()
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server).pay(event, authorizer)
    assert excinfo.value.kind is SettlementErrorKind.PROTOCOL
    assert authorizer.calls == []            # 署名まで行かない
    assert server.count("/settle") == 0


def test_signature_failure_is_classified():
    with fake_x402_server() as server:
        authorizer = FakeAuthorizer(raises=RuntimeError("hsm unavailable"))
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server).pay(event, authorizer)
    assert excinfo.value.kind is SettlementErrorKind.SIGNATURE
    assert server.count("/settle") == 0


def test_insufficient_funds_at_verify():
    with fake_x402_server(verify_response={"isValid": False, "invalidReason": "insufficient_funds"}) as server:
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server).pay(event, FakeAuthorizer())
    assert excinfo.value.kind is SettlementErrorKind.INSUFFICIENT_FUNDS
    assert server.count("/settle") == 0      # 検証で落ちたら settle しない


def test_settlement_failure_is_classified():
    with fake_x402_server(settle_response={"success": False, "errorReason": "nonce_already_used",
                                           "transaction": "", "network": TEST_NETWORK}) as server:
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server).pay(event, FakeAuthorizer())
    assert excinfo.value.kind is SettlementErrorKind.SETTLEMENT
    assert "nonce_already_used" in excinfo.value.reason


def test_success_without_transaction_hash_is_rejected():
    with fake_x402_server(settle_response={"success": True, "transaction": "", "network": TEST_NETWORK}) as server:
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server).pay(event, FakeAuthorizer())
    assert excinfo.value.kind is SettlementErrorKind.PROTOCOL


def test_timeout_is_classified_and_settle_is_not_retried():
    with fake_x402_server(delay_seconds=1.0) as server:
        client = client_for(server, timeout=0.2, retries=1)
        requirements = None
        with pytest.raises(X402PaymentError) as excinfo:
            requirements = client.fetch_requirements(f"{server.url}/resource")
    assert excinfo.value.kind is SettlementErrorKind.TIMEOUT
    assert requirements is None


def test_settle_is_never_retried_on_server_error():
    with fake_x402_server(settle_status=500, settle_response={"error": "boom"}) as server:
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        with pytest.raises(X402PaymentError) as excinfo:
            client_for(server, retries=2).pay(event, FakeAuthorizer())
    assert excinfo.value.kind is SettlementErrorKind.NETWORK
    assert server.count("/settle") == 1      # 二重決済を避けるため settle はリトライしない


def test_verify_is_retried_on_server_error():
    with fake_x402_server(verify_status=503, verify_response={"error": "unavailable"}) as server:
        event = make_event("ev1", amount="0.25").model_copy(update={"endpoint": f"{server.url}/resource"})
        client = client_for(server, retries=2)
        client.client.backoff = 0
        with pytest.raises(X402PaymentError):
            client.pay(event, FakeAuthorizer())
    assert server.count("/verify") == 3      # 初回 + リトライ2回


def test_supported_endpoint():
    with fake_x402_server() as server:
        supported = client_for(server).supported()
    assert supported["kinds"][0]["network"] == TEST_NETWORK
