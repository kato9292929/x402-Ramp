"""P3: freee / MF への仕訳送信・送信単位・再送防止・API エラー時のファイル退避。"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import make_event
from fake_accounting import TOKEN, fake_accounting_server

from x402_ramp.adapters.ledger import FreeeLedgerSink, MfLedgerSink
from x402_ramp.config import load_accounting_api_config
from x402_ramp.httpjson import JsonHttpClient
from x402_ramp.journalize import journalize
from x402_ramp.models import ControlStatus, Side
from x402_ramp.ports import LedgerSink, NotConfigured

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("FREEE_API_TOKEN", "FREEE_COMPANY_ID", "MF_API_TOKEN", "MF_OFFICE_ID"):
        monkeypatch.delenv(name, raising=False)


def api_config(**overrides):
    api = load_accounting_api_config(CONFIG_DIR / "accounting_api.yaml")
    return api.model_copy(update=overrides) if overrides else api


def sink_for(cls, server, tmp_path, config, *, api=None, book_id="123"):
    api = api or api_config()
    software = api.freee if cls is FreeeLedgerSink else api.mf
    http = JsonHttpClient(base_url=server.url, timeout=5.0, retries=0,
                          default_headers={"Authorization": f"Bearer {TOKEN}"})
    return cls(out_dir=tmp_path, fmt=config.fmt, config_dir=CONFIG_DIR,
               api=api, software=software, http=http, token=TOKEN, book_id=book_id)


def two_events(config):
    return journalize([
        make_event("ev1", amount="0.25", ts="2026-07-01T00:00:00Z", tx_ref="0xTX1"),
        make_event("ev2", amount="1.00", ts="2026-07-02T00:00:00Z", tx_ref="0xTX2"),
    ], config)


def test_both_sinks_require_their_credentials(tmp_path, config):
    with pytest.raises(NotConfigured) as freee:
        FreeeLedgerSink(out_dir=tmp_path, fmt=config.fmt, config_dir=CONFIG_DIR)
    assert set(freee.value.missing) == {"FREEE_API_TOKEN", "FREEE_COMPANY_ID"}
    with pytest.raises(NotConfigured) as mf:
        MfLedgerSink(out_dir=tmp_path, fmt=config.fmt, config_dir=CONFIG_DIR)
    assert set(mf.value.missing) == {"MF_API_TOKEN", "MF_OFFICE_ID"}


def test_freee_sends_one_manual_journal_per_payment(tmp_path, config):
    lines = two_events(config)
    with fake_accounting_server() as server:
        sink = sink_for(FreeeLedgerSink, server, tmp_path, config)
        assert isinstance(sink, LedgerSink)
        result = sink.write(lines)
        posts = server.posts()

    assert result.ok and result.written == 4 and len(posts) == 2      # 2決済 = 2伝票（各2行）
    assert posts[0]["path"] == "/api/1/manual_journals"
    assert posts[0]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    body = posts[0]["body"]
    assert body["company_id"] == "123" and body["issue_date"] == "2026-07-01"
    assert body["ref_number"] == "0xTX1"
    sides = [d["entry_side"] for d in body["details"]]
    assert sides == ["credit", "debit"] or sides == ["debit", "credit"]
    debit = next(d for d in body["details"] if d["entry_side"] == "debit")
    assert debit["account_item_code"] == "5210"                       # vendor_category の勘定
    assert debit["amount"] == "0.25"                                  # 元通貨・小数2桁
    assert debit["segment_1_tag_code"] == "research"
    assert "tax_code" in debit


def test_mf_payload_uses_its_own_field_names(tmp_path, config):
    lines = two_events(config)
    with fake_accounting_server() as server:
        sink_for(MfLedgerSink, server, tmp_path, config, book_id="office-1").write(lines)
        body = server.posts()[0]["body"]
        headers = server.posts()[0]["headers"]
    assert body["office_id"] == "office-1" and body["recognized_at"] == "2026-07-01"
    assert {i["side"] for i in body["items"]} == {"debit", "credit"}
    assert body["items"][0]["account_code"] and body["items"][0]["tax_category"] == "対象外"
    assert body["items"][0]["currency"] == "USDC"       # 元通貨で送る（円換算は確定しない）
    assert headers["Idempotency-Key"] == "0xTX1"


def test_daily_batch_sends_one_journal_per_date(tmp_path, config):
    lines = journalize([
        make_event("ev1", amount="0.25", ts="2026-07-01T01:00:00Z", tx_ref="0xA"),
        make_event("ev2", amount="0.50", ts="2026-07-01T02:00:00Z", tx_ref="0xB"),
        make_event("ev3", amount="0.75", ts="2026-07-02T01:00:00Z", tx_ref="0xC"),
    ], config)
    with fake_accounting_server() as server:
        sink = sink_for(FreeeLedgerSink, server, tmp_path, config,
                        api=api_config(send_unit="daily_batch"))
        result = sink.write(lines)
        posts = server.posts()
    assert result.written == 6 and len(posts) == 2
    assert len(posts[0]["body"]["details"]) == 4       # 7/1 の2決済ぶん
    assert posts[0]["body"]["ref_number"] == "2026-07-01"


def test_rerun_does_not_duplicate(tmp_path, config):
    lines = two_events(config)
    with fake_accounting_server() as server:
        first = sink_for(FreeeLedgerSink, server, tmp_path, config).write(lines)
        second = sink_for(FreeeLedgerSink, server, tmp_path, config).write(lines)
        posts = server.posts()
    assert first.written == 4 and second.written == 0 and second.skipped == 4
    assert len(posts) == 2
    sent = [json.loads(l) for l in (tmp_path / "ledger_sent.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {r["key"] for r in sent} == {"0xTX1", "0xTX2"}
    assert {r["sink"] for r in sent} == {"freee"}


def test_two_sinks_keep_separate_send_history(tmp_path, config):
    lines = two_events(config)
    with fake_accounting_server() as server:
        sink_for(FreeeLedgerSink, server, tmp_path, config).write(lines)
        mf = sink_for(MfLedgerSink, server, tmp_path, config).write(lines)
    assert mf.written == 4          # freee に送った履歴は MF の送信を止めない


def test_blocked_lines_are_not_sent(tmp_path, config):
    lines = journalize([make_event("ng", amount="1.01", tx_ref="0xNG")], config)
    blocked = [l.model_copy(update={"control_status": ControlStatus.BLOCKED}) for l in lines]
    with fake_accounting_server() as server:
        result = sink_for(FreeeLedgerSink, server, tmp_path, config).write(blocked)
        assert server.posts() == []
    assert result.written == 0 and result.skipped == 2


def test_api_error_falls_back_to_files_and_records_unsent(tmp_path, config):
    lines = two_events(config)
    with fake_accounting_server(status=500, response={"error": "boom"}) as server:
        result = sink_for(FreeeLedgerSink, server, tmp_path, config).write(lines)

    assert not result.ok and result.written == 0 and len(result.errors) == 2
    # 退避先: 会計取込用の CSV/JSON がちゃんと出ている
    assert (tmp_path / "journal.csv").exists() and (tmp_path / "journal.json").exists()
    unsent = [json.loads(l) for l in (tmp_path / "ledger_unsent.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {r["key"] for r in unsent} == {"0xTX1", "0xTX2"}
    assert not (tmp_path / "ledger_sent.jsonl").exists()      # 送信済みにしない

    with fake_accounting_server() as server:                   # 復旧後は送れる
        retry = sink_for(FreeeLedgerSink, server, tmp_path, config).write(lines)
        assert len(server.posts()) == 2
    assert retry.written == 4


def test_fallback_can_be_disabled(tmp_path, config):
    lines = two_events(config)
    with fake_accounting_server(status=500, response={"error": "boom"}) as server:
        sink = sink_for(FreeeLedgerSink, server, tmp_path, config,
                        api=api_config(fallback_to_file=False))
        result = sink.write(lines)
    assert result.errors and not (tmp_path / "journal.csv").exists()


def test_amounts_are_sent_in_the_native_currency(tmp_path, config):
    lines = journalize([make_event("ev1", amount="0.25", tx_ref="0xA")], config)
    with fake_accounting_server() as server:
        sink = sink_for(MfLedgerSink, server, tmp_path, config)
        sink.write(lines)
        item = server.posts()[0]["body"]["items"][0]
    assert item["currency"] == "USDC"
    assert item["amount"] == "0.25"           # 元通貨・小数2桁で送る
    assert sink.rounding_warnings == []


def test_rounding_is_never_silent(tmp_path, config):
    """円建て起票（amount_decimals=0）に切り替えると端数が落ちる。黙って落とさない。"""
    api = api_config()
    api = api.model_copy(update={"freee": api.freee.model_copy(update={"amount_decimals": 0})})
    lines = journalize([make_event("ev1", amount="0.25", tx_ref="0xA")], config)
    with fake_accounting_server() as server:
        sink = sink_for(FreeeLedgerSink, server, tmp_path, config, api=api)
        sink.write(lines)
        amounts = [d["amount"] for d in server.posts()[0]["body"]["details"]]
    assert amounts == [0, 0]
    assert len(sink.rounding_warnings) == 2
    assert "0.25 -> 0" in sink.rounding_warnings[0]
