"""P2: Ramp への取引書込と冪等性。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import make_event
from fake_ramp import CLIENT_ID, CLIENT_SECRET, fake_ramp_server

from x402_ramp.adapters.ramp_ledger import RampLedgerSink
from x402_ramp.config import load_ramp_config
from x402_ramp.control import ControlEngine
from x402_ramp.journalize import journalize
from x402_ramp.models import ControlStatus, Side
from x402_ramp.ports import LedgerSink, NotConfigured
from x402_ramp.ramp_client import RampClient

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
WRITE_PATH = "/developer/v1/transactions"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("RAMP_API_KEY", "RAMP_API_SECRET", "RAMP_API_BASE"):
        monkeypatch.delenv(name, raising=False)


def sink_for(server, tmp_path, config, **kwargs) -> RampLedgerSink:
    ramp = load_ramp_config(CONFIG_DIR / "ramp_api.yaml")
    client = RampClient(base_url=server.url, client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
                        token_path=ramp.token_path, scopes=ramp.scopes, timeout=5.0, retries=0)
    return RampLedgerSink(out_dir=tmp_path, fmt=config.fmt, config_dir=CONFIG_DIR,
                          client=client, ramp=ramp, **kwargs)


def test_requires_credentials(tmp_path, config):
    with pytest.raises(NotConfigured):
        RampLedgerSink(out_dir=tmp_path, fmt=config.fmt, config_dir=CONFIG_DIR)


def test_writes_one_transaction_per_payment(tmp_path, config):
    lines = journalize([make_event("ev1", amount="0.25", tx_ref="0xTX1"),
                        make_event("ev2", amount="1.00", tx_ref="0xTX2")], config)
    with fake_ramp_server() as server:
        sink = sink_for(server, tmp_path, config)
        assert isinstance(sink, LedgerSink)
        result = sink.write(lines)
        posts = server.posts(WRITE_PATH)

    assert result.ok and result.written == 2 and result.skipped == 0
    assert len(posts) == 2                                  # 借方行だけ（貸方は送らない）
    body = posts[0]["body"]
    assert body["external_id"] == "ev1"
    assert body["amount"] == 25                             # 0.25 -> 最小単位
    assert body["currency_code"] == "USDC"
    assert body["blockchain"]["tx_hash"] == "0xTX1"
    assert body["accounting"]["cost_center"] == "research"
    assert posts[0]["headers"]["Idempotency-Key"] == "0xTX1"


def test_second_run_does_not_duplicate(tmp_path, config):
    lines = journalize([make_event("ev1", tx_ref="0xTX1")], config)
    with fake_ramp_server() as server:
        first = sink_for(server, tmp_path, config).write(lines)
        second = sink_for(server, tmp_path, config).write(lines)   # 台帳を読み直した別インスタンス
        posts = server.posts(WRITE_PATH)

    assert first.written == 1 and second.written == 0 and second.skipped == 1
    assert len(posts) == 1
    sent = [json.loads(l) for l in (tmp_path / "ramp_sent.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sent[0]["idempotency_key"] == "0xTX1" and sent[0]["ramp_id"] == "txn_created"


def test_blocked_lines_are_not_sent(tmp_path, config):
    lines = journalize([make_event("ng", amount="1.01", tx_ref="0xTX9")], config)
    blocked = [l.model_copy(update={"control_status": ControlStatus.BLOCKED}) for l in lines]
    with fake_ramp_server() as server:
        result = sink_for(server, tmp_path, config).write(blocked)
        assert server.posts(WRITE_PATH) == []
    assert result.written == 0 and result.skipped == 1


def test_api_errors_are_collected_and_retryable_next_run(tmp_path, config):
    lines = journalize([make_event("ev1", tx_ref="0xTX1")], config)
    with fake_ramp_server(write_status=500, write_body={"error": "boom"}) as server:
        result = sink_for(server, tmp_path, config).write(lines)
    assert not result.ok and result.written == 0 and len(result.errors) == 1
    assert not (tmp_path / "ramp_sent.jsonl").exists()      # 送信済みにしない

    with fake_ramp_server() as server:                       # 復旧後に送れる
        retry = sink_for(server, tmp_path, config).write(lines)
        assert len(server.posts(WRITE_PATH)) == 1
    assert retry.written == 1


def test_idempotency_key_falls_back_to_event_id(tmp_path, config):
    lines = journalize([make_event("ev-no-tx", tx_ref="")], config)
    with fake_ramp_server() as server:
        sink_for(server, tmp_path, config).write(lines)
        posts = server.posts(WRITE_PATH)
    assert posts[0]["headers"]["Idempotency-Key"] == "ev-no-tx"
    assert posts[0]["body"]["blockchain"] == {}
