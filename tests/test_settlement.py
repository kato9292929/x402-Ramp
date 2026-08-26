"""P1: 確定 tx hash の書き戻しと settlements.jsonl。"""
from __future__ import annotations

import json

from conftest import make_event

from x402_ramp.journalize import journalize
from x402_ramp.settlement import (
    SettlementRecord,
    apply_settlements,
    summarize,
    write_settlements,
)
from x402_ramp.x402_client import SettlementResult


def test_tx_hash_is_written_back_without_changing_identifiers(config):
    events = [make_event("ev1", tx_ref=""), make_event("ev2", tx_ref="")]
    lines = journalize(events, config)
    settlements = {
        "ev1": SettlementResult(event_id="ev1", success=True, transaction="0xTX1", network="eip155:84532"),
    }
    new_events, new_lines = apply_settlements(events, lines, settlements)

    assert new_events[0].tx_ref == "0xTX1" and new_events[1].tx_ref == ""
    assert new_events[0].event_id == "ev1"                     # 発行済み識別子は動かさない
    ev1_lines = [l for l in new_lines if l.event_id == "ev1"]
    assert {l.tx_ref for l in ev1_lines} == {"0xTX1"}
    assert {l.line_id for l in ev1_lines} == {"ev1-D", "ev1-C"}
    assert all(l.tx_ref == "" for l in new_lines if l.event_id == "ev2")


def test_failed_settlement_is_not_written_back(config):
    events = [make_event("ev1", tx_ref="")]
    lines = journalize(events, config)
    settlements = {"ev1": SettlementResult(event_id="ev1", success=False, error_kind="timeout")}
    new_events, new_lines = apply_settlements(events, lines, settlements)
    assert new_events[0].tx_ref == "" and all(l.tx_ref == "" for l in new_lines)


def test_settlement_records_and_summary(tmp_path):
    records = [
        SettlementRecord.settled(
            SettlementResult(event_id="a", success=True, transaction="0xA", network="eip155:84532",
                             payer="0xP"), control_status="ok"),
        SettlementRecord.failed("b", "insufficient_funds", "残高不足", "ok"),
        SettlementRecord.not_attempted("c", "統制でブロック（per_tx）", "blocked"),
    ]
    path = write_settlements(tmp_path / "settlements.jsonl", records)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["status"] for r in rows] == ["settled", "failed", "not_attempted"]
    assert rows[0]["tx_hash"] == "0xA" and rows[1]["error_kind"] == "insufficient_funds"
    assert rows[2]["control_status"] == "blocked"
    assert summarize(records) == {"settled": 1, "failed": 1, "not_attempted": 1}
