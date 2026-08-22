"""2. 正規化: 重複入力->ユニーク出力 / 未知vendor->uncategorized＋警告。"""
from __future__ import annotations

from decimal import Decimal

from conftest import nested_payload, raw

from x402_ramp.normalize import normalize_currency, normalize_events


def codes(result) -> set[str]:
    return {w.code for w in result.warnings}


def test_duplicate_tx_ref_is_deduped(config):
    events = [raw(nested_payload(), seq=1), raw(nested_payload(), seq=2)]
    result = normalize_events(events, config)
    assert result.count == 1
    assert result.duplicates == 1
    assert "duplicate_event" in codes(result)


def test_unknown_vendor_falls_to_uncategorized_with_warning(config):
    payload = nested_payload(resource={"vendor": "mystery-labs-api"})
    result = normalize_events([raw(payload)], config)
    event = result.events[0]
    assert event.category == "uncategorized"
    assert event.debit_account == config.accounts.fallback_debit_account
    assert "unknown_vendor" in codes(result)


def test_unknown_agent_falls_to_unassigned_cost_center(config):
    payload = nested_payload(agent={"id": "agent-unknown-99"})
    result = normalize_events([raw(payload)], config)
    assert result.events[0].cost_center == config.accounts.unassigned_cost_center
    assert "unknown_agent" in codes(result)


def test_missing_tx_ref_gets_derived_id_and_reason_warning(config):
    payload = nested_payload()
    del payload["payment"]["tx_hash"]
    result = normalize_events([raw(payload, seq=7)], config)
    event = result.events[0]
    assert event.tx_ref == ""
    assert event.event_id.startswith("ev_")
    assert "missing_tx_ref" in codes(result)
    # 由来が追えること
    assert (event.source, event.seq) == ("test.jsonl", 7)


def test_missing_tx_ref_events_stay_distinct(config):
    p1, p2 = nested_payload(), nested_payload()
    del p1["payment"]["tx_hash"]
    del p2["payment"]["tx_hash"]
    result = normalize_events([raw(p1, seq=1), raw(p2, seq=2)], config)
    assert result.count == 2
    assert len({e.event_id for e in result.events}) == 2


def test_currency_normalization():
    assert normalize_currency("usdc") == ("USDC", True)
    assert normalize_currency("USDC.e") == ("USDC", True)
    assert normalize_currency(" usd-coin ") == ("USDC", True)
    assert normalize_currency("wat") == ("WAT", False)


def test_unknown_currency_warns(config):
    payload = nested_payload(payment={"asset": "wat"})
    result = normalize_events([raw(payload)], config)
    assert "unknown_currency" in codes(result)


def test_flat_v6_shape_is_supported(config):
    payload = {
        "schema": "x402.log.v6",
        "ts": "2026-07-05T00:00:00Z",
        "agent_id": "agent-ops-01",
        "wallet": "0xw",
        "vendor": "gpu-cloud-x",
        "endpoint": "https://gpu-cloud-x.example/v1/infer",
        "amount": "5.00",
        "asset": "usdc",
        "network": "base",
        "facilitator": "facilitator.x402.example",
        "tx_hash": "0xflat",
    }
    event = normalize_events([raw(payload)], config).events[0]
    assert (event.category, event.cost_center, event.currency) == ("compute", "ops", "USDC")
    assert event.amount == Decimal("5.00")


def test_amount_jpy_is_derived_from_rate_with_provenance(config):
    payload = nested_payload(fx={"jpy_rate": "157.20", "rate_source": "coingecko",
                                "fetched_at": "2026-07-05T01:00:00Z"})
    event = normalize_events([raw(payload)], config).events[0]
    assert event.amount_jpy == Decimal("0.25") * Decimal("157.20")
    assert event.fx_rate_source == "coingecko"
    assert event.fx_fetched_at == "2026-07-05T01:00:00Z"


def test_month_attribution_uses_utc_boundary(config):
    early = nested_payload(timestamp="2026-07-01T00:00:00Z")
    late = nested_payload(timestamp="2026-06-30T23:59:59Z", payment={"tx_hash": "0xjune"})
    result = normalize_events([raw(early, seq=1), raw(late, seq=2)], config)
    months = {e.tx_ref: e.month for e in result.events}
    assert months["0xdeadbeef"] == "2026-07"
    assert months["0xjune"] == "2026-06"
