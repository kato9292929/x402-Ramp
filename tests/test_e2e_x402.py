"""P1 の E2E: run-all --signer x402 を偽 facilitator に対して通す。

実鍵は使わない（テスト専用の使い捨て鍵。資金なし・testnet 想定）。
"""
from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path

import pytest
from fake_x402 import TEST_TX, fake_x402_server

from x402_ramp.cli import main
from x402_ramp.config import load_config
from x402_ramp.models import ControlStatus, JournalLine, NormalizedEvent
from x402_ramp.output import read_jsonl, validate_csv_header

ROOT = Path(__file__).resolve().parents[1]
TEST_KEY = "0x" + "11" * 32          # 使い捨てのテスト鍵（本番鍵ではない）
pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("eth_account") is None,
    reason="eth-account 未インストール（実署名は任意依存）",
)


def write_log(path: Path, server_url: str) -> None:
    def rec(i, agent, vendor, amount, path_suffix="resource"):
        return {
            "type": "x402.payment.settled",
            "timestamp": f"2026-07-0{i}T00:00:00Z",
            "agent": {"id": agent, "wallet": "0xW"},
            "resource": {"vendor": vendor, "url": f"{server_url}/{path_suffix}"},
            "payment": {"amount": amount, "asset": "USDC", "chain": "base-sepolia",
                        "facilitator": server_url},
        }
    rows = [
        rec(1, "agent-research-01", "acme-data-api", "0.25"),
        rec(2, "agent-research-01", "acme-data-api", "0.25"),
        rec(3, "agent-research-01", "acme-data-api", "0.25", "resource-poor"),   # 残高不足にする
        rec(4, "agent-research-01", "chain-index-api", "1.01"),                  # per_tx 超過で blocked
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


@pytest.fixture
def run(tmp_path, monkeypatch):
    def verify(body):
        url = body["paymentPayload"]["resource"]["url"]
        if url.endswith("resource-poor"):
            return {"isValid": False, "invalidReason": "insufficient_funds"}
        return {"isValid": True, "payer": "0xPAYER"}

    with fake_x402_server(verify_response=verify) as server:
        log = tmp_path / "payments.jsonl"
        write_log(log, server.url)
        out = tmp_path / "out"
        monkeypatch.setenv("X402_SIGNER_KEY", TEST_KEY)
        monkeypatch.setenv("X402_NETWORK", "base-sepolia")
        monkeypatch.setenv("X402_FACILITATOR_URL", server.url)
        rc = main([
            "run-all", "--signer", "x402",
            "--input", str(log), "--config", str(ROOT / "config"), "--out", str(out),
            "--env-file", str(tmp_path / "absent.env"),
        ])
        assert rc == 0
        yield out, server


def test_settled_payments_get_their_tx_hash_written_back(run):
    out, _ = run
    lines = read_jsonl(out / "journal.jsonl", JournalLine)
    settled = [l for l in lines if l.control_status is ControlStatus.OK]
    assert settled, "成立した決済の仕訳が無い"
    assert {l.tx_ref for l in settled} == {TEST_TX}
    events = read_jsonl(out / "normalized.jsonl", NormalizedEvent)
    assert TEST_TX in {e.tx_ref for e in events}


def test_failed_payment_is_recorded_and_not_booked(run):
    out, _ = run
    records = [json.loads(l) for l in (out / "settlements.jsonl").read_text(encoding="utf-8").splitlines()]
    by_status = {}
    for r in records:
        by_status.setdefault(r["status"], []).append(r)
    assert len(by_status["settled"]) == 2
    assert len(by_status["failed"]) == 1
    assert by_status["failed"][0]["error_kind"] == "insufficient_funds"
    assert len(by_status["not_attempted"]) == 1          # 統制でブロックされた分

    failed_event = by_status["failed"][0]["event_id"]
    lines = read_jsonl(out / "journal.jsonl", JournalLine)
    assert failed_event not in {l.event_id for l in lines}   # 成立していない決済は起票しない


def test_blocked_payment_is_never_settled(run):
    out, server = run
    lines = read_jsonl(out / "journal.jsonl", JournalLine)
    blocked = [l for l in lines if l.control_status is ControlStatus.BLOCKED]
    assert blocked and blocked[0].control_rule == "per_tx"
    # blocked のぶんは facilitator に一切届いていない: 成立2 + 失敗1 = 3 回だけ
    assert server.count("/verify") == 3
    assert server.count("/settle") == 2


def test_outputs_still_pass_accounting_format_validation(run):
    out, _ = run
    config = load_config(ROOT / "config")
    validate_csv_header(out / "journal.csv", config.fmt)
    reconciliation = (out / "reconciliation.csv").read_text(encoding="utf-8")
    assert "cost_center" in reconciliation
