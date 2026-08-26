"""4. 統制エンジン: per_tx / cost_center_monthly / category_monthly の上限判定。

判定順は per_tx -> cost_center -> category（最初に超過したもので止める）。
※ 作業指示書 5章の本文には category を先に書いた箇条書きがあるが、
   同章の見出しと 6章タスク4の受け入れ条件は per_tx -> cost_center -> category。
   受け入れ条件側を正とした（README「仕様の解釈」に記載）。

累計は UTC 月境界で管理し、決済確定時刻 ts の月に帰属させる。
blocked は累計に加算しない（決済が起きていないため）。
flagged（事後監査モード）は決済自体は起きているので累計に加算する。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Optional

from .config import Rules
from .models import ControlStatus, JournalLine, NormalizedEvent, ViolationMode

RULE_PER_TX = "per_tx"
RULE_COST_CENTER = "cost_center_monthly"
RULE_CATEGORY = "category_monthly"


@dataclass(frozen=True)
class Decision:
    event_id: str
    status: ControlStatus
    rule: str = ""
    reason: str = ""
    limit: Optional[Decimal] = None
    observed: Optional[Decimal] = None

    @property
    def allowed(self) -> bool:
        return self.status is not ControlStatus.BLOCKED


@dataclass
class ControlEngine:
    """決定的な統制エンジン。LLM は一切使わない。"""

    rules: Rules
    mode: Optional[ViolationMode] = None
    category_usage: dict[tuple[str, str], Decimal] = field(default_factory=dict)
    cost_center_usage: dict[tuple[str, str], Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode is None:
            self.mode = self.rules.mode

    # --- 参照 -------------------------------------------------------------
    def category_total(self, month: str, category: str) -> Decimal:
        return self.category_usage.get((month, category), Decimal("0"))

    def cost_center_total(self, month: str, cost_center: str) -> Decimal:
        return self.cost_center_usage.get((month, cost_center), Decimal("0"))

    # --- 判定 -------------------------------------------------------------
    def _violation_status(self) -> ControlStatus:
        return ControlStatus.BLOCKED if self.mode is ViolationMode.BLOCK else ControlStatus.FLAGGED

    def evaluate(self, event: NormalizedEvent, *, commit: bool = True) -> Decision:
        month, category, cost_center = event.month, event.category, event.cost_center
        amount = event.amount

        # 1. per-tx 上限（category override 優先）
        per_tx_limit = self.rules.per_tx_limit(category)
        if amount > per_tx_limit:
            return self._violation(event, RULE_PER_TX, per_tx_limit, amount,
                                   f"1決済あたり上限 {per_tx_limit} を超過（{amount}）", commit)

        # 2. cost_center 月次上限
        cc_limit = self.rules.cost_center_monthly.get(cost_center)
        cc_after = self.cost_center_total(month, cost_center) + amount
        if cc_limit is not None and cc_after > cc_limit:
            return self._violation(event, RULE_COST_CENTER, cc_limit, cc_after,
                                   f"cost_center '{cost_center}' の{month}累計 {cc_after} が上限 {cc_limit} を超過", commit)

        # 3. category 月次上限
        cat_limit = self.rules.category_monthly.get(category)
        cat_after = self.category_total(month, category) + amount
        if cat_limit is not None and cat_after > cat_limit:
            return self._violation(event, RULE_CATEGORY, cat_limit, cat_after,
                                   f"category '{category}' の{month}累計 {cat_after} が上限 {cat_limit} を超過", commit)

        if commit:
            self._accumulate(event)
        return Decision(event_id=event.event_id, status=ControlStatus.OK)

    def _violation(self, event, rule, limit, observed, reason, commit) -> Decision:
        status = self._violation_status()
        # flag モード（事後監査）は決済が成立しているので累計に乗せる
        if commit and status is ControlStatus.FLAGGED:
            self._accumulate(event)
        return Decision(
            event_id=event.event_id, status=status, rule=rule,
            reason=reason, limit=limit, observed=observed,
        )

    def _accumulate(self, event: NormalizedEvent) -> None:
        ck = (event.month, event.category)
        sk = (event.month, event.cost_center)
        self.category_usage[ck] = self.category_usage.get(ck, Decimal("0")) + event.amount
        self.cost_center_usage[sk] = self.cost_center_usage.get(sk, Decimal("0")) + event.amount

    def rollback(self, event: NormalizedEvent) -> None:
        """決済が成立しなかったイベントの累計を戻す。

        判定ロジックは変えない。authorize 済みで加算した分を、決済失敗の事実に合わせて
        取り消すためだけの操作（P1 の失敗系で使う）。
        """
        ck = (event.month, event.category)
        sk = (event.month, event.cost_center)
        if ck in self.category_usage:
            self.category_usage[ck] -= event.amount
        if sk in self.cost_center_usage:
            self.cost_center_usage[sk] -= event.amount

    def evaluate_all(self, events: Iterable[NormalizedEvent]) -> dict[str, Decision]:
        ordered = sorted(events, key=lambda e: (e.ts, e.event_id))
        return {e.event_id: self.evaluate(e) for e in ordered}


def apply_decisions(lines: Iterable[JournalLine], decisions: dict[str, Decision]) -> list[JournalLine]:
    """仕訳行に統制判定の結果を焼き込む。"""
    out: list[JournalLine] = []
    for line in lines:
        decision = decisions.get(line.event_id)
        if decision is None:
            out.append(line)
            continue
        out.append(
            line.model_copy(update={
                "control_status": decision.status,
                "control_rule": decision.rule,
                "control_reason": decision.reason,
            })
        )
    return out
