"""CLI: ingest / normalize / journalize / control / export / reconcile / run-all。"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional, Sequence

from . import control as control_mod
from .adapters import DEFAULTS, Adapters, build_adapters
from .adapters.registry import CHAINS, LEDGERS, POLICIES, SIGNERS
from .config import Config, load_config
from .control import ControlEngine
from .ingest import ingest_paths
from .journalize import journalize, totals_by_side
from .models import ControlStatus, JournalLine, NormalizedEvent, Side, ViolationMode
from .normalize import normalize_events
from .output import read_jsonl, write_jsonl
from .ports import NotConfigured, VerifyStatus
from .reconcile import reconcile, write_reconciliation_csv
from .settlement import SettlementRecord, apply_settlements, summarize, write_settlements
from .settings import load_dotenv
from .wrapper import X402PaymentWrapper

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

    @property
    def chain_verification(self) -> Path:
        return self.out / "chain_verification.jsonl"

    @property
    def settlements(self) -> Path:
        return self.out / "settlements.jsonl"


def write_verifications(path: Path, verifications) -> Path:
    """オンチェーン照合結果を JSONL に落とす（noop のときは呼ばれない）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for v in verifications:
            fh.write(json.dumps({
                "event_id": v.event_id,
                "status": v.status.value,
                "tx_ref": v.tx_ref,
                "observed_amount": None if v.observed_amount is None else str(v.observed_amount),
                "reason": v.reason,
            }, ensure_ascii=False) + "\n")
    return path


# --- 各ステップ -------------------------------------------------------------
def step_ingest(args, config: Config, paths: Paths, adapters: Adapters):
    result = ingest_paths(args.input, strict=not args.lenient)
    write_jsonl(paths.raw, result.events)
    print(f"[ingest] {result.count} events / parse errors: {len(result.errors)} -> {paths.raw}")
    if result.errors:
        for err in result.errors:
            print(f"  ! {err['source']}:{err['seq']} {err['error']}", file=sys.stderr)
    return result


def step_normalize(args, config: Config, paths: Paths, adapters: Adapters):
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


def step_journalize(args, config: Config, paths: Paths, adapters: Adapters):
    events = read_jsonl(paths.normalized, NormalizedEvent)
    lines = journalize(events, config)
    write_jsonl(paths.draft, lines)
    totals = totals_by_side(lines)
    print(f"[journalize] {len(lines)} lines / debit={totals[Side.DEBIT]} credit={totals[Side.CREDIT]} -> {paths.draft}")
    return lines


def step_control(args, config: Config, paths: Paths, adapters: Adapters):
    events = read_jsonl(paths.normalized, NormalizedEvent)
    lines = read_jsonl(paths.draft, JournalLine)

    # ポリシーは PolicySource 経由で受け取る（既定は config/rules.yaml）
    rules = adapters.rules()
    mode = ViolationMode(args.mode) if args.mode else rules.mode
    engine = ControlEngine(rules=rules, mode=mode)

    # オンチェーン照合（既定 noop = ログの値を信頼する）
    verifications = [adapters.chain.verify(event) for event in events]
    mismatches = [v for v in verifications if v.is_problem]
    if any(v.status is not VerifyStatus.SKIPPED for v in verifications):
        write_verifications(paths.chain_verification, verifications)
        print(f"[control] chain={adapters.chain.name} 照合 {len(verifications)}件 / 不一致 {len(mismatches)}件"
              f" -> {paths.chain_verification}")
    for v in mismatches:
        print(f"  ! chain mismatch {v.event_id} {v.reason}", file=sys.stderr)

    # 事前ブロック境界を実際に通す: blocked のとき署名器は呼ばれない。
    wrapper = X402PaymentWrapper(engine=engine, sign_fn=adapters.signer)
    decisions = {}
    records: list[SettlementRecord] = []
    failed_events: set[str] = set()
    for event in sorted(events, key=lambda e: (e.ts, e.event_id)):
        result = wrapper.pay(event)
        decisions[event.event_id] = result.decision
        status = result.decision.status.value
        if result.decision.status is ControlStatus.BLOCKED:
            records.append(SettlementRecord.not_attempted(
                event.event_id, f"統制でブロック（{result.decision.rule}）", status))
        elif result.failed:
            failed_events.add(event.event_id)
            records.append(SettlementRecord.failed(
                event.event_id, result.error_kind, result.error_reason, status))
            print(f"  ! settlement {result.error_kind} {event.event_id} {result.error_reason}",
                  file=sys.stderr)
        else:
            settlement = getattr(adapters.signer, "settlements", {}).get(event.event_id)
            if settlement is not None:
                records.append(SettlementRecord.settled(settlement, status))

    stamped = control_mod.apply_decisions(lines, decisions)

    # 実署名を使ったときだけ: 確定した tx hash を書き戻し、成立しなかった決済は起票しない
    settlements = getattr(adapters.signer, "settlements", None)
    if settlements is not None:
        events, stamped = apply_settlements(events, stamped, settlements)
        write_jsonl(paths.normalized, events)
        if failed_events:
            dropped = sum(1 for l in stamped if l.event_id in failed_events)
            stamped = [l for l in stamped if l.event_id not in failed_events]
            print(f"[control] 決済不成立 {len(failed_events)}件 / 仕訳から除外した行 {dropped}")
        write_settlements(paths.settlements, records)
        print(f"[control] settlements {summarize(records)} -> {paths.settlements}")

    write_jsonl(paths.journal, stamped)

    counts: dict[str, int] = {}
    for d in decisions.values():
        counts[d.status.value] = counts.get(d.status.value, 0) + 1
    signed = getattr(adapters.signer, "call_count", None)
    signed_text = "" if signed is None else f" / signed={signed}"
    print(f"[control] mode={mode.value} signer={adapters.signer.name} policy={adapters.policy.name} "
          f"{counts}{signed_text} -> {paths.journal}")
    for d in decisions.values():
        if d.status is not ControlStatus.OK:
            print(f"  ! {d.status.value} {d.event_id} [{d.rule}] {d.reason}")
    return stamped


def step_export(args, config: Config, paths: Paths, adapters: Adapters):
    lines = read_jsonl(paths.journal, JournalLine)
    result = adapters.ledger.write(lines)
    for artifact in result.artifacts:
        print(f"[export] sink={result.sink} -> {artifact}")
    print(f"[export] written={result.written} skipped={result.skipped}"
          f"{' errors=' + str(result.errors) if result.errors else ''}")
    return lines


def step_reconcile(args, config: Config, paths: Paths, adapters: Adapters):
    lines = read_jsonl(paths.journal, JournalLine)
    # 上限は統制で使ったものと同じ供給元（PolicySource）から取る
    report = reconcile(lines, replace(config, rules=adapters.rules()))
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


def step_run_all(args, config: Config, paths: Paths, adapters: Adapters):
    step_ingest(args, config, paths, adapters)
    step_normalize(args, config, paths, adapters)
    step_journalize(args, config, paths, adapters)
    step_control(args, config, paths, adapters)
    step_export(args, config, paths, adapters)
    return step_reconcile(args, config, paths, adapters)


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
    parser.add_argument("--signer", choices=sorted(SIGNERS), default=DEFAULTS["signer"],
                        help="署名の差込口（既定: mock = 実署名しない）")
    parser.add_argument("--policy", choices=sorted(POLICIES), default=DEFAULTS["policy"],
                        help="統制ルールの供給元（既定: config = config/rules.yaml）")
    parser.add_argument("--ledger", choices=sorted(LEDGERS), default=DEFAULTS["ledger"],
                        help="会計台帳の書き出し先（既定: file = CSV/JSON）")
    parser.add_argument("--chain", choices=sorted(CHAINS), default=DEFAULTS["chain"],
                        help="オンチェーン照合（既定: noop = ログの値を信頼）")
    parser.add_argument("--env-file", default=".env", help="環境変数ファイル（存在すれば読む）")
    parser.add_argument("--lenient", action="store_true", help="パースエラーを致命扱いにしない")
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    load_dotenv(args.env_file)
    config = load_config(args.config)
    paths = Paths(out=Path(args.out))
    paths.out.mkdir(parents=True, exist_ok=True)
    try:
        adapters = build_adapters(
            signer=args.signer, policy=args.policy, ledger=args.ledger, chain=args.chain,
            config_dir=Path(args.config), out_dir=paths.out, fmt=config.fmt,
        )
    except NotConfigured as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not adapters.is_default:
        print(f"[adapters] {adapters.summary}")
    try:
        STEPS[args.command](args, config, paths, adapters)
    except NotImplementedError as exc:
        # 設定は揃っているが実装がまだの差込口（P1〜P3）を踏んだ場合
        print(f"error: {exc}", file=sys.stderr)
        return 3
    return 0
