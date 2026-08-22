"""7. 月次突合レポート: 誰が・何に・いくら／上限に対する消化率と違反件数。

集計は仕訳の借方行のみを対象にする（借方合計 = 貸方合計 は 3章で検証済み）。
- debit_total  : 借方合計（blocked も含む＝journal の借方合計と一致する）
- settled      : 実際に決済が成立した分（ok + flagged）＝上限の消化に効く分
- blocked      : 事前ブロックで決済されなかった分（消化に効かない）
- utilization  : settled ÷ limit（上限が無いスコープは空欄）
件数（tx_count）は内訳として出すが、主指標は金額・消化率・違反件数。
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Iterable, Optional

from .config import Config
from .models import ControlStatus, JournalLine, Side

SCOPES = ("category", "cost_center", "vendor", "agent")

HEADERS = [
    "month",
    "scope",
    "key",
    "currency",
    "tx_count",
    "debit_total",
    "settled",
    "blocked",
    "flagged",
    "limit",
    "utilization",
    "violations",
]

ZERO = Decimal("0")


@dataclass
class Bucket:
    month: str
    scope: str
    key: str
    currency: str
    tx_count: int = 0
    debit_total: Decimal = ZERO
    settled: Decimal = ZERO
    blocked: Decimal = ZERO
    flagged: Decimal = ZERO
    violations: int = 0
    limit: Optional[Decimal] = None

    @property
    def utilization(self) -> Optional[Decimal]:
        if self.limit is None or self.limit == 0:
            return None
        return (self.settled / self.limit).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    @staticmethod
    def _money(value: Optional[Decimal]) -> str:
        if value is None:
            return ""
        return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    def as_row(self) -> dict:
        return {
            "month": self.month,
            "scope": self.scope,
            "key": self.key,
            "currency": self.currency,
            "tx_count": self.tx_count,
            "debit_total": self._money(self.debit_total),
            "settled": self._money(self.settled),
            "blocked": self._money(self.blocked),
            "flagged": self._money(self.flagged),
            "limit": self._money(self.limit),
            "utilization": "" if self.utilization is None else str(self.utilization),
            "violations": self.violations,
        }


@dataclass
class Reconciliation:
    buckets: list[Bucket] = field(default_factory=list)

    def rows(self) -> list[dict]:
        return [b.as_row() for b in self.buckets]

    def by_scope(self, scope: str) -> dict[tuple[str, str], Bucket]:
        return {(b.month, b.key): b for b in self.buckets if b.scope == scope}


def _limit_for(config: Config, scope: str, key: str) -> Optional[Decimal]:
    if scope == "category":
        return config.rules.category_monthly.get(key)
    if scope == "cost_center":
        return config.rules.cost_center_monthly.get(key)
    if scope == "agent":
        # agent_cost_center.csv の monthly_limit は参考値（統制の判定には使わない）
        mapping = config.agents.get(key)
        return mapping.monthly_limit if mapping else None
    return None


def reconcile(lines: Iterable[JournalLine], config: Config) -> Reconciliation:
    buckets: dict[tuple[str, str, str, str], Bucket] = {}

    def bucket(month: str, scope: str, key: str, currency: str) -> Bucket:
        k = (month, scope, key, currency)
        if k not in buckets:
            buckets[k] = Bucket(month=month, scope=scope, key=key, currency=currency,
                                limit=_limit_for(config, scope, key))
        return buckets[k]

    for line in lines:
        if line.side is not Side.DEBIT:
            continue
        keys = {
            "category": line.category,
            "cost_center": line.cost_center,
            "vendor": line.vendor or "(unknown)",
            "agent": line.agent_id or "(unknown)",
            "all": "TOTAL",
        }
        for scope, key in keys.items():
            b = bucket(line.month, scope, key, line.currency)
            b.tx_count += 1
            b.debit_total += line.amount
            if line.control_status is ControlStatus.BLOCKED:
                b.blocked += line.amount
                b.violations += 1
            elif line.control_status is ControlStatus.FLAGGED:
                b.flagged += line.amount
                b.settled += line.amount
                b.violations += 1
            else:
                b.settled += line.amount

    order = {s: i for i, s in enumerate(SCOPES)}
    ordered = sorted(
        buckets.values(),
        key=lambda b: (b.month, order.get(b.scope, len(SCOPES)), b.key, b.currency),
    )
    return Reconciliation(buckets=ordered)


def write_reconciliation_csv(path: Path | str, report: Reconciliation) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=HEADERS, lineterminator="\n")
        writer.writeheader()
        for row in report.rows():
            writer.writerow(row)
    return path
