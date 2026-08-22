"""8. E2E: サンプル決済 -> 仕訳 -> 統制 -> 出力(CSV/JSON) -> 突合 を1コマンドで。"""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest

from x402_ramp.cli import main
from x402_ramp.config import load_config
from x402_ramp.models import ControlStatus, JournalLine, Side
from x402_ramp.output import read_jsonl, validate_csv_header, validate_csv_rows, validate_journal_json


@pytest.fixture(scope="module")
def run(tmp_path_factory, request):
    root = Path(__file__).resolve().parents[1]
    out = tmp_path_factory.mktemp("out")
    rc = main([
        "run-all",
        "--input", str(root / "samples" / "sample_payments.jsonl"),
        "--config", str(root / "config"),
        "--out", str(out),
    ])
    assert rc == 0
    return out


@pytest.fixture(scope="module")
def config():
    return load_config(Path(__file__).resolve().parents[1] / "config")


def read_reconciliation(out: Path) -> list[dict]:
    with (out / "reconciliation.csv").open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_all_artifacts_are_written(run):
    for name in ("normalized.jsonl", "warnings.jsonl", "journal.jsonl",
                 "journal.csv", "journal.json", "journal.schema.json", "reconciliation.csv"):
        assert (run / name).exists(), name


def test_journal_is_balanced_and_two_lines_per_event(run):
    lines = read_jsonl(run / "journal.jsonl", JournalLine)
    debit = sum((l.amount for l in lines if l.side is Side.DEBIT), Decimal("0"))
    credit = sum((l.amount for l in lines if l.side is Side.CREDIT), Decimal("0"))
    assert debit == credit
    assert len(lines) % 2 == 0
    assert len({l.event_id for l in lines}) * 2 == len(lines)


def test_duplicates_removed_from_sample(run, config):
    # サンプルには同一 tx_hash の再送が1件含まれている
    raw_lines = sum(1 for l in (Path(__file__).resolve().parents[1] / "samples" / "sample_payments.jsonl")
                    .read_text(encoding="utf-8").splitlines() if l.strip())
    events = {l.event_id for l in read_jsonl(run / "journal.jsonl", JournalLine)}
    assert len(events) == raw_lines - 1


def test_csv_and_json_pass_format_validation(run, config):
    validate_csv_header(run / "journal.csv", config.fmt)
    rows = validate_csv_rows(run / "journal.csv", config.fmt)
    doc = validate_journal_json(run / "journal.json")
    assert rows == len(doc.lines)


def test_reconciliation_matches_journal_debit_totals(run, config):
    lines = read_jsonl(run / "journal.jsonl", JournalLine)
    expected: dict[tuple[str, str], Decimal] = {}
    for line in lines:
        if line.side is Side.DEBIT:
            key = (line.month, line.category)
            expected[key] = expected.get(key, Decimal("0")) + line.amount
    actual = {
        (row["month"], row["key"]): Decimal(row["debit_total"])
        for row in read_reconciliation(run) if row["scope"] == "category"
    }
    assert actual == {k: v.quantize(Decimal("0.01")) for k, v in expected.items()}


def test_reconciliation_total_row_matches_whole_journal(run):
    lines = read_jsonl(run / "journal.jsonl", JournalLine)
    debit = sum((l.amount for l in lines if l.side is Side.DEBIT), Decimal("0"))
    totals = sum(Decimal(row["debit_total"]) for row in read_reconciliation(run) if row["scope"] == "all")
    assert totals == debit


def test_expected_control_outcomes_on_sample(run):
    lines = read_jsonl(run / "journal.jsonl", JournalLine)
    by_event = {l.event_id: l for l in lines if l.side is Side.DEBIT}
    blocked = {e: l for e, l in by_event.items() if l.control_status is ControlStatus.BLOCKED}
    rules = {l.control_rule for l in blocked.values()}
    # per_tx / cost_center_monthly / category_monthly の3種すべてがサンプルで発火する
    assert rules == {"per_tx", "cost_center_monthly", "category_monthly"}
    assert len(blocked) == 5


def test_limits_are_never_exceeded_by_settled_amounts(run, config):
    for row in read_reconciliation(run):
        if row["scope"] in ("category", "cost_center") and row["limit"]:
            assert Decimal(row["settled"]) <= Decimal(row["limit"]), row


def test_uncategorized_and_unassigned_appear(run):
    lines = read_jsonl(run / "journal.jsonl", JournalLine)
    assert any(l.category == "uncategorized" for l in lines)
    assert any(l.cost_center == "unassigned" for l in lines)
    assert any(l.tx_ref == "" for l in lines)


def test_flag_mode_outputs_flagged_instead_of_blocked(tmp_path):
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "flag"
    assert main([
        "run-all", "--mode", "flag",
        "--input", str(root / "samples" / "sample_payments.jsonl"),
        "--config", str(root / "config"),
        "--out", str(out),
    ]) == 0
    lines = read_jsonl(out / "journal.jsonl", JournalLine)
    statuses = {l.control_status for l in lines}
    assert ControlStatus.FLAGGED in statuses
    assert ControlStatus.BLOCKED not in statuses
    flagged_events = {l.event_id for l in lines if l.control_status is ControlStatus.FLAGGED}
    assert len(flagged_events) >= 5
