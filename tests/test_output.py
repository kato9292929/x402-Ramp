"""6. 出力: CSV ヘッダ検証 / JSON スキーマ検証 / 列マッピングが外部設定で決まること。"""
from __future__ import annotations

import csv
from decimal import Decimal

import pytest
from conftest import make_event

from x402_ramp.journalize import journalize
from x402_ramp.models import ControlStatus, JournalDocument
from x402_ramp.output import (
    validate_csv_header,
    validate_csv_rows,
    validate_journal_json,
    write_journal_csv,
    write_journal_json,
)


@pytest.fixture
def lines(config):
    return journalize([make_event("ev1"), make_event("ev2", amount="1.00")], config)


def test_csv_header_matches_accounting_format(tmp_path, config, lines):
    path = write_journal_csv(tmp_path / "journal.csv", lines, config.fmt)
    assert validate_csv_header(path, config.fmt) == config.fmt.headers
    assert validate_csv_rows(path, config.fmt) == len(lines)


def test_csv_values_use_configured_labels_and_formats(tmp_path, config, lines):
    path = write_journal_csv(tmp_path / "journal.csv", lines, config.fmt)
    with path.open(encoding=config.fmt.encoding, newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["貸借"] == "借方"
    assert rows[1]["貸借"] == "貸方"
    assert rows[0]["取引日"] == "2026/07/05"       # date_format による変換
    assert rows[0]["金額"] == "0.25"               # amount_quantize による桁揃え
    assert rows[0]["統制ステータス"] == "OK"


def test_csv_header_mismatch_is_detected(tmp_path, config, lines):
    path = write_journal_csv(tmp_path / "journal.csv", lines, config.fmt)
    tampered = config.fmt.model_copy(deep=True)
    tampered.columns[0].header = "日付"
    with pytest.raises(ValueError):
        validate_csv_header(path, tampered)


def test_json_passes_schema_validation(tmp_path, config, lines):
    path = write_journal_json(tmp_path / "journal.json", lines)
    doc = validate_journal_json(path)
    assert isinstance(doc, JournalDocument)
    assert len(doc.lines) == len(lines)
    assert doc.lines[0].amount == Decimal("0.25")   # float ではなく Decimal で復元される


def test_include_statuses_can_exclude_blocked_rows(tmp_path, config, lines):
    blocked = [l.model_copy(update={"control_status": ControlStatus.BLOCKED}) for l in lines[:2]]
    fmt = config.fmt.model_copy(deep=True)
    fmt.include_statuses = ["ok"]
    path = write_journal_csv(tmp_path / "journal.csv", blocked + lines[2:], fmt)
    assert validate_csv_rows(path, fmt) == len(lines) - 2
