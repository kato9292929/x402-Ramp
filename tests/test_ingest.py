"""1. ログ取込の受け入れ条件: サンプルログ N件、パースエラー0件、件数一致。"""
from __future__ import annotations

import pytest

from x402_ramp.ingest import ingest_jsonl


def test_sample_log_parses_without_errors(sample_log):
    expected = sum(1 for line in sample_log.read_text(encoding="utf-8").splitlines() if line.strip())
    result = ingest_jsonl(sample_log)
    assert result.errors == []
    assert result.count == expected
    assert result.line_count == expected


def test_amounts_are_not_floats(sample_log):
    result = ingest_jsonl(sample_log)
    for event in result.events:
        amount = event.payload.get("amount") or event.payload["payment"]["amount"]
        assert not isinstance(amount, float)


def test_parse_error_is_fatal_in_strict_mode(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"a": 1}\nnot json\n', encoding="utf-8")
    with pytest.raises(ValueError):
        ingest_jsonl(bad)
    lenient = ingest_jsonl(bad, strict=False)
    assert lenient.count == 1 and len(lenient.errors) == 1
