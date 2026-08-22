"""CLI: ingest / normalize / journalize / control / export / reconcile / run-all。"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional, Sequence

from . import control as control_mod
from .config import Config, load_config
from .control import ControlEngine
from .ingest import ingest_paths
from .journalize import journalize, totals_by_side
from .models import ControlStatus, JournalLine, NormalizedEvent, Side, ViolationMode, Warning_
from .normalize import normalize_events
from .output import (
    read_jsonl,
    validate_csv_header,
    validate_csv_rows,
    validate_journal_json,
    write_jsonl,
    write_journal_csv,
    write_journal_json,
    write_journal_schema,
)
from .reconcile import reconcile, write_reconciliation_csv
from .wrapper import MockSigner, X402PaymentWrapper

DEFAULT_INPUT = "samples/sample_payments.jsonl"
DEFAULT_OUT = "out"
DEFAULT_CONFIG = "config"

logger = logging.getLogger("x402_ramp")


@dataclass
class Paths:
    out: Path

    @property
    def raw(self) -> Path:
        return self.out / "raw_events.jsonl"

    @property
    def normalized(self) -> Path:
        return self.out / "normalized.jsonl"

    @property
    def warnings(self) -> Path:
        return self.out / "warnings.jsonl"

    @property
    def draft(self) -> Path:
        return self.out / "journal_draft.jsonl"

    @property
    def journal(self) -> Path:
        return self.out / "journal.jsonl"

    @property
    def journal_csv(self) -> Path:
        return self.out / "journal.csv"

    @property
    def journal_json(self) -> Path:
        return self.out / "journal.json"

    @property
    def schema(self) -> Path:
        return self.out / "journal.schema.json"

    @property
    def reconciliation(self) -> Path:
        return self.out / "reconciliation.csv"


# --- 各ステップ -------------------------------------------------------------
def step_ingest(args, config: Config, paths: Paths):
    result = ingest_paths(args.input, strict=not args.lenient)
    write_jsonl(paths.raw, result.events)
    print(f"[ingest] {result.count} events / parse errors: {len(result.errors)} -> {paths.raw}")
    if result.errors:
        for err in result.errors:
            print(f"  ! {err['source']}:{err['seq']} {err['error']}", file=sys.stderr)
    return result


def step_normalize(args, config: Config, paths: Paths):
    from .models import RawEvent

    raw_events = read_jsonl(paths.raw, RawEvent)
    result = normalize_events(raw_events, config)
    write_jsonl(paths.normalized, result.events)
    write_jsonl(paths.warnings, result.warnings)
    codes: dict[str, int] = {}
    for w in result.warnings:
        codes[w.code] = codes.get(w.code, 0) + 1
    print(f"[normalize] {result.count} events (重複除外 {result.duplicates}) -> {paths.normalized}")
    if codes:
        print(f"[normalize] warnings: {codes} -> {paths.warnings}")
    return result


def step_journalize(args, config: Config, paths: Paths):
    events = read_jsonl(paths.normalized, NormalizedEvent)
    lines = journalize(events, config)
    write_jsonl(paths.draft, lines)
    totals = totals_by_side(lines)
    print(f"[journalize] {len(lines)} lines / debit={totals[Side.DEBIT]} credit={totals[Side.CREDIT]} -> {paths.draft}")
    return lines


def step_control(args, config: Config, paths: Paths):
    events = read_jsonl(paths.normalized, NormalizedEvent)
    lines = read_jsonl(paths.draft, JournalLine)
    mode = ViolationMode(args.mode) if args.mode else config.rules.mode
    engine = ControlEngine(rules=config.rules, mode=mode)

    # 事前ブロック境界を実際に通す: blocked のとき mock_sign は呼ばれない。
    signer = MockSigner()
    wrapper = X402PaymentWrapper(engine=engine, sign_fn=signer)
    decisions = {}
    for event in sorted(events, key=lambda e: (e.ts, e.event_id)):
        result = wrapper.pay(event)
        decisions[event.event_id] = result.decision

    stamped = control_mod.apply_decisions(lines, decisions)
    write_jsonl(paths.journal, stamped)

    counts: dict[str, int] = {}
    for d in decisions.values():
        counts[d.status.value] = counts.get(d.status.value, 0) + 1
    print(f"[control] mode={mode.value} {counts} / signed={signer.call_count} -> {paths.journal}")
    for d in decisions.values():
        if d.status is not ControlStatus.OK:
            print(f"  ! {d.status.value} {d.event_id} [{d.rule}] {d.reason}")
    return stamped


def step_export(args, config: Config, paths: Paths):
    lines = read_jsonl(paths.journal, JournalLine)
    write_journal_csv(paths.journal_csv, lines, config.fmt)
    write_journal_json(paths.journal_json, lines)
    write_journal_schema(paths.schema)
    validate_csv_header(paths.journal_csv, config.fmt)
    rows = validate_csv_rows(paths.journal_csv, config.fmt)
    doc = validate_journal_json(paths.journal_json)
    print(f"[export] csv rows={rows} (header/型検証 OK) -> {paths.journal_csv}")
    print(f"[export] json lines={len(doc.lines)} (スキーマ検証 OK) -> {paths.journal_json}")
    return lines


def step_reconcile(args, config: Config, paths: Paths):
    lines = read_jsonl(paths.journal, JournalLine)
    report = reconcile(lines, config)
    write_reconciliation_csv(paths.reconciliation, report)
    print(f"[reconcile] {len(report.buckets)} rows -> {paths.reconciliation}")
    for b in report.buckets:
        if b.scope in ("category", "cost_center"):
            util = "-" if b.utilization is None else f"{b.utilization * 100:.2f}%"
            print(
                f"  {b.month} {b.scope:<12} {b.key:<16} settled={b.settled:>10} "
                f"blocked={b.blocked:>8} limit={b.limit or '-':>8} 消化率={util:>8} 違反={b.violations}"
            )
    return report


def step_run_all(args, config: Config, paths: Paths):
    step_ingest(args, config, paths)
    step_normalize(args, config, paths)
    step_journalize(args, config, paths)
    step_control(args, config, paths)
    step_export(args, config, paths)
    return step_reconcile(args, config, paths)


STEPS = {
    "ingest": step_ingest,
    "normalize": step_normalize,
    "journalize": step_journalize,
    "control": step_control,
    "export": step_export,
    "reconcile": step_reconcile,
    "run-all": step_run_all,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="x402-ramp",
        description="x402 決済ログ -> 正規化 -> 仕訳 -> 統制 -> 会計取込CSV/JSON -> 月次突合",
    )
    parser.add_argument("command", choices=sorted(STEPS), help="実行するステップ")
    parser.add_argument("--input", "-i", nargs="+", default=[DEFAULT_INPUT], help="決済ログ(JSONL)")
    parser.add_argument("--config", "-c", default=DEFAULT_CONFIG, help="設定ディレクトリ")
    parser.add_argument("--out", "-o", default=DEFAULT_OUT, help="出力ディレクトリ")
    parser.add_argument("--mode", choices=["block", "flag"], default=None,
                        help="統制モード（rules.yaml の on_violation.mode を上書き）")
    parser.add_argument("--lenient", action="store_true", help="パースエラーを致命扱いにしない")
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    config = load_config(args.config)
    paths = Paths(out=Path(args.out))
    paths.out.mkdir(parents=True, exist_ok=True)
    STEPS[args.command](args, config, paths)
    return 0
