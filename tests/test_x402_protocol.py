"""P1: x402 v2 のエンコーディングと型（一次情報の仕様に対する契約テスト）。"""
from __future__ import annotations

from decimal import Decimal

import pytest

from x402_ramp.x402_protocol import (
    DEFAULT_NETWORK,
    Authorization,
    PaymentPayload,
    PaymentRequired,
    PaymentRequirements,
    ResourceInfo,
    SettlementResponse,
    VerifyResponse,
    X402ProtocolError,
    b64_decode_json,
    b64_encode_json,
    chain_id_of,
    decode_payment_required,
    from_atomic_units,
    normalize_network,
    to_atomic_units,
)
from fake_x402 import payment_required_body


def test_network_aliases_and_chain_id():
    assert normalize_network("base-sepolia") == "eip155:84532"
    assert normalize_network("eip155:8453") == "eip155:8453"
    assert chain_id_of("base-sepolia") == 84532
    with pytest.raises(X402ProtocolError):
        chain_id_of("solana:devnet")


def test_atomic_unit_round_trip():
    assert to_atomic_units(Decimal("0.25")) == "250000"
    assert to_atomic_units(Decimal("5.00")) == "5000000"
    assert from_atomic_units("250000") == Decimal("0.25")
    # USDC は6桁。表現できない端数は署名前に弾く
    with pytest.raises(X402ProtocolError):
        to_atomic_units(Decimal("0.0000001"))


def test_decode_payment_required_from_header():
    header = b64_encode_json(payment_required_body("250000"))
    required = decode_payment_required(header)
    assert required.x402Version == 2
    requirements = required.select(network=DEFAULT_NETWORK)
    assert (requirements.scheme, requirements.amount) == ("exact", "250000")
    assert requirements.asset_name == "USDC" and requirements.decimals == 6


def test_select_rejects_unsupported_pair():
    required = PaymentRequired.from_dict(payment_required_body("1", network="eip155:8453"))
    with pytest.raises(X402ProtocolError, match="対応可能な支払い方法がありません"):
        required.select(network="eip155:84532")


def test_payment_payload_header_round_trip():
    requirements = PaymentRequirements.from_dict(payment_required_body("250000")["accepts"][0])
    payload = PaymentPayload(
        resource=ResourceInfo(url="https://api.example.test/v1/x"),
        accepted=requirements,
        signature="0x" + "ab" * 65,
        authorization=Authorization(
            from_="0xFROM", to=requirements.payTo, value="250000",
            validAfter="1", validBefore="2", nonce="0x" + "cd" * 32,
        ),
    )
    decoded = b64_decode_json(payload.to_header())
    assert decoded["x402Version"] == 2
    assert decoded["payload"]["authorization"]["from"] == "0xFROM"
    assert decoded["accepted"]["network"] == "eip155:84532"


def test_broken_header_is_rejected():
    with pytest.raises(X402ProtocolError):
        decode_payment_required("not-base64!!")
    with pytest.raises(X402ProtocolError):
        b64_decode_json(b64_encode_json("not-an-object")) if False else decode_payment_required(
            b64_encode_json({"x402Version": 2, "accepts": []})
        )


def test_response_schemas():
    verify = VerifyResponse.from_dict({"isValid": False, "invalidReason": "insufficient_funds"})
    assert verify.isValid is False and verify.invalidReason == "insufficient_funds"
    settle = SettlementResponse.from_dict(
        {"success": True, "transaction": "0xabc", "network": "base-sepolia", "payer": "0xP"}
    )
    assert settle.success and settle.transaction == "0xabc"
    assert settle.network == "eip155:84532"      # CAIP-2 に正規化される
    with pytest.raises(X402ProtocolError):
        SettlementResponse.from_dict("nope")
