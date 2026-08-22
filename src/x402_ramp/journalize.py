"""3. 仕訳生成: normalized_event 1件 -> 借方・貸方の2行。

借方 = category に対応する費用勘定（cost_center を付す）
貸方 = USDC出金（未払）勘定
借方合計 = 貸方合計 を各イベントで検証する。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from .config import Config
from .models import ControlStatus, JournalLine, NormalizedEvent, Side

MEMO_TEMPLATE = "{vendor} {endpoint} via {facilitator}"


def build_memo(event: NormalizedEvent) -> str:
    memo = MEMO_TEMPLATE.format(
        vendor=event.vendor or "(vendor未設定)",
        endpoint=event.endpoint or "(endpoint未設定)",
        facilitator=event.facilitator or "(facilitator未設定)",
    )
    return " ".join(memo.split())


def journalize_event(event: NormalizedEvent, config: Config) -> list[JournalLine]:
    accounts = config.accounts
    memo = build_memo(event)
    common = dict(
        event_id=event.event_id,
        date=event.date,
        category=event.category,
        cost_center=event.cost_center,
        amount=event.amount,
        currency=event.currency,
        memo=memo,
        tx_ref=event.tx_ref,
        control_status=ControlStatus.OK,
        vendor=event.vendor,
        agent_id=event.agent_id,
        month=event.month,
    )
    debit = JournalLine(
        line_id=f"{event.event_id}-D",
        side=Side.DEBIT,
        account=event.debit_account or accounts.fallback_debit_account,
        account_name=event.debit_account_name or accounts.fallback_debit_account_name,
        **common,
    )
    credit = JournalLine(
        line_id=f"{event.event_id}-C",
        side=Side.CREDIT,
        account=accounts.credit_account,
        account_name=accounts.credit_account_name,
        **common,
    )
    assert_balanced([debit, credit], scope=event.event_id)
    return [debit, credit]


def journalize(events: Iterable[NormalizedEvent], config: Config) -> list[JournalLine]:
    lines: list[JournalLine] = []
    for event in events:
        lines.extend(journalize_event(event, config))
    assert_balanced(lines, scope="all")
    return lines


def totals_by_side(lines: Iterable[JournalLine]) -> dict[Side, Decimal]:
    totals = {Side.DEBIT: Decimal("0"), Side.CREDIT: Decimal("0")}
    for line in lines:
        totals[line.side] += line.amount
    return totals


def assert_balanced(lines: Iterable[JournalLine], scope: str = "") -> None:
    totals = totals_by_side(lines)
    if totals[Side.DEBIT] != totals[Side.CREDIT]:
        raise ValueError(
            f"借方合計と貸方合計が不一致 ({scope}): "
            f"debit={totals[Side.DEBIT]} credit={totals[Side.CREDIT]}"
        )
