from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from x402_ramp.config import Config, load_config
from x402_ramp.models import NormalizedEvent, RawEvent

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = REPO_ROOT / "config"
SAMPLE_LOG = REPO_ROOT / "samples" / "sample_payments.jsonl"


@pytest.fixture
def config() -> Config:
    return load_config(CONFIG_DIR)


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def sample_log() -> Path:
    return SAMPLE_LOG


def make_event(
    event_id: str = "ev_test",
    *,
    amount: str = "0.25",
    category: str = "data",
    cost_center: str = "research",
    ts: str = "2026-07-05T00:00:00Z",
    vendor: str = "acme-data-api",
    agent_id: str = "agent-research-01",
    currency: str = "USDC",
    tx_ref: str = "0xtest",
) -> NormalizedEvent:
    return NormalizedEvent(
        event_id=event_id,
        ts=ts,
        agent_id=agent_id,
        wallet="0xwallet",
        vendor=vendor,
        endpoint="https://example.test/v1/thing",
        chain="base",
        facilitator="facilitator.x402.example",
        tx_ref=tx_ref,
        amount=Decimal(amount),
        currency=currency,
        category=category,
        cost_center=cost_center,
        debit_account="5210",
        debit_account_name="データ仕入費",
    )


def raw(payload: dict, seq: int = 1, source: str = "test.jsonl") -> RawEvent:
    return RawEvent(source=source, seq=seq, payload=payload)


def nested_payload(**overrides) -> dict:
    payload = {
        "type": "x402.payment.settled",
        "timestamp": "2026-07-05T01:02:03Z",
        "agent": {"id": "agent-research-01", "wallet": "0xwallet"},
        "resource": {"vendor": "acme-data-api", "url": "https://api.acme-data.example/v1/quotes"},
        "payment": {
            "amount": "0.25",
            "asset": "USDC",
            "chain": "base",
            "facilitator": "facilitator.x402.example",
            "tx_hash": "0xdeadbeef",
        },
    }
    for key, value in overrides.items():
        if key in ("agent", "resource", "payment") and isinstance(value, dict):
            payload[key] = {**payload[key], **value}
        else:
            payload[key] = value
    return payload
