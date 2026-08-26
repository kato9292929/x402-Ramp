"""決済確定の記録と、tx_ref の書き戻し。

第1フェーズの成果物（journal.csv / journal.json / reconciliation.csv）の形は変えない。
決済の成否は out/settlements.jsonl と警告に出す。実署名を使ったときだけ生成される。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .models import JournalLine, NormalizedEvent
from .x402_client import SettlementResult


@dataclass(frozen=True)
class SettlementRecord:
    """1決済ぶんの結果。settlements.jsonl の1行。"""

    event_id: str
    status: str                 # settled / failed / not_attempted
    tx_hash: str = ""
    network: str = ""
    payer: str = ""
    error_kind: str = ""
    error_reason: str = ""
    control_status: str = ""

    @classmethod
    def settled(cls, result: SettlementResult, control_status: str = "") -> "SettlementRecord":
        return cls(
            event_id=result.event_id, status="settled", tx_hash=result.transaction,
            network=result.network, payer=result.payer, control_status=control_status,
        )

    @classmethod
    def failed(cls, event_id: str, kind: str, reason: str, control_status: str = "") -> "SettlementRecord":
        return cls(event_id=event_id, status="failed", error_kind=kind,
                   error_reason=reason, control_status=control_status)

    @classmethod
    def not_attempted(cls, event_id: str, reason: str, control_status: str = "") -> "SettlementRecord":
        return cls(event_id=event_id, status="not_attempted", error_reason=reason,
                   control_status=control_status)

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "status": self.status,
            "tx_hash": self.tx_hash,
            "network": self.network,
            "payer": self.payer,
            "error_kind": self.error_kind,
            "error_reason": self.error_reason,
            "control_status": self.control_status,
        }


def write_settlements(path: Path | str, records: Iterable[SettlementRecord]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
    return path


def apply_settlements(
    events: Sequence[NormalizedEvent],
    lines: Sequence[JournalLine],
    settlements: dict[str, SettlementResult],
) -> tuple[list[NormalizedEvent], list[JournalLine]]:
    """確定した tx hash を正規化イベントと仕訳行の tx_ref に書き戻す。

    event_id は tx_ref が無いとき source+seq から作っているので、書き戻しても
    event_id / line_id は変えない（既に発行済みの識別子を動かさないため）。
    """
    tx_by_event = {
        event_id: result.transaction
        for event_id, result in settlements.items()
        if result.success and result.transaction
    }
    if not tx_by_event:
        return list(events), list(lines)

    new_events = [
        e.model_copy(update={"tx_ref": tx_by_event[e.event_id]}) if e.event_id in tx_by_event else e
        for e in events
    ]
    new_lines = [
        l.model_copy(update={"tx_ref": tx_by_event[l.event_id]}) if l.event_id in tx_by_event else l
        for l in lines
    ]
    return new_events, new_lines


def summarize(records: Sequence[SettlementRecord]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        counts[record.status] = counts.get(record.status, 0) + 1
    return counts
