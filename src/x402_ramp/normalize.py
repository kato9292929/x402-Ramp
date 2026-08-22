"""2. 正規化: 生イベント -> normalized_event。

- tx_ref による重複排除
- 通貨コード正規化
- vendor -> category / account、agent_id -> cost_center の写像適用
- 写像に無い vendor は uncategorized に落とし、警告を出す
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Optional

from .config import Config
from .models import NormalizedEvent, RawEvent, Warning_

logger = logging.getLogger("x402_ramp.normalize")

# 案1 / 案6 でログ形状が違うため、フィールドごとに探索パスを持つ（先勝ち）。
FIELD_PATHS: dict[str, list[str]] = {
    "ts": ["timestamp", "ts", "settled_at", "payment.settled_at", "paid_at"],
    "agent_id": ["agent.id", "agent_id", "agent"],
    "wallet": ["agent.wallet", "wallet", "payer", "payment.payer"],
    "vendor": ["resource.vendor", "vendor", "payee.vendor", "seller"],
    "endpoint": ["resource.url", "endpoint", "resource_url", "url", "resource"],
    "chain": ["payment.chain", "chain", "network"],
    "facilitator": ["payment.facilitator", "facilitator"],
    "tx_ref": ["payment.tx_hash", "tx_hash", "tx_ref", "transaction_hash", "payment.tx_ref"],
    "amount": ["payment.amount", "amount", "value"],
    "currency": ["payment.asset", "asset", "currency", "payment.currency"],
    "amount_jpy": ["fx.amount_jpy", "amount_jpy"],
    "fx_rate": ["fx.jpy_rate", "fx_rate", "jpy_rate"],
    "fx_rate_source": ["fx.rate_source", "fx_rate_source", "rate_source"],
    "fx_fetched_at": ["fx.fetched_at", "fx_fetched_at", "rate_fetched_at"],
}

# 通貨（資産コード）の正規化表。
CURRENCY_ALIASES = {
    "USDC": "USDC",
    "USDC.E": "USDC",
    "USDBC": "USDC",
    "USD-COIN": "USDC",
    "USD_COIN": "USDC",
    "USDC-BASE": "USDC",
    "EURC": "EURC",
    "USD": "USD",
    "JPY": "JPY",
}


@dataclass
class NormalizeResult:
    events: list[NormalizedEvent] = field(default_factory=list)
    warnings: list[Warning_] = field(default_factory=list)
    duplicates: int = 0

    @property
    def count(self) -> int:
        return len(self.events)


def _dig(payload: dict, path: str) -> Any:
    cur: Any = payload
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _pick(payload: dict, key: str) -> Any:
    for path in FIELD_PATHS.get(key, [key]):
        value = _dig(payload, path)
        if value not in (None, ""):
            return value
    return None


def normalize_currency(raw: Optional[str]) -> tuple[str, bool]:
    """(正規化後コード, 既知かどうか) を返す。"""
    if not raw:
        return "", False
    key = str(raw).strip().upper().replace(" ", "")
    if key in CURRENCY_ALIASES:
        return CURRENCY_ALIASES[key], True
    return key, False


def _derive_event_id(raw: RawEvent, tx_ref: str) -> str:
    if tx_ref:
        return tx_ref
    digest = hashlib.sha256(f"{raw.source}:{raw.seq}".encode("utf-8")).hexdigest()
    return f"ev_{digest[:32]}"


def _dec(value) -> Optional[Decimal]:
    if value in (None, ""):
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def normalize_events(raw_events: Iterable[RawEvent], config: Config) -> NormalizeResult:
    result = NormalizeResult()
    accounts = config.accounts
    seen: dict[str, str] = {}

    for raw in raw_events:
        payload = raw.payload
        tx_ref = str(_pick(payload, "tx_ref") or "").strip()
        event_id = _derive_event_id(raw, tx_ref)

        def warn(code: str, message: str) -> None:
            w = Warning_(code=code, event_id=event_id, source=raw.source, seq=raw.seq, message=message)
            result.warnings.append(w)
            logger.warning("[%s] %s (%s:%s)", code, message, raw.source, raw.seq)

        if not tx_ref:
            warn(
                "missing_tx_ref",
                "オンチェーン tx hash が無い（facilitator がログに tx を返していない）。"
                f" event_id を source+seq から生成: {event_id}",
            )

        dedupe_key = tx_ref or event_id
        if dedupe_key in seen:
            result.duplicates += 1
            warn("duplicate_event", f"重複イベントを除外（既出: {seen[dedupe_key]}）")
            continue
        seen[dedupe_key] = f"{raw.source}:{raw.seq}"

        vendor = str(_pick(payload, "vendor") or "").strip()
        agent_id = str(_pick(payload, "agent_id") or "").strip()

        vendor_map = config.vendors.get(vendor)
        if vendor_map is None:
            warn("unknown_vendor", f"写像表に無い vendor: '{vendor}' -> {accounts.uncategorized_category}")
            category = accounts.uncategorized_category
            debit_account = accounts.fallback_debit_account
            debit_account_name = accounts.fallback_debit_account_name
        else:
            category = vendor_map.category
            debit_account = vendor_map.account
            debit_account_name = vendor_map.account_name

        agent_map = config.agents.get(agent_id)
        if agent_map is None:
            warn("unknown_agent", f"写像表に無い agent_id: '{agent_id}' -> {accounts.unassigned_cost_center}")
            cost_center = accounts.unassigned_cost_center
        else:
            cost_center = agent_map.cost_center

        currency, known_currency = normalize_currency(_pick(payload, "currency"))
        if not known_currency:
            warn("unknown_currency", f"正規化表に無い通貨コード: '{currency or _pick(payload, 'currency')}'")

        amount = _dec(_pick(payload, "amount"))
        if amount is None:
            warn("missing_amount", "amount が無いためイベントを除外")
            continue

        fx_rate = _dec(_pick(payload, "fx_rate"))
        amount_jpy = _dec(_pick(payload, "amount_jpy"))
        if amount_jpy is None and fx_rate is not None:
            amount_jpy = amount * fx_rate

        try:
            event = NormalizedEvent(
                event_id=event_id,
                ts=_pick(payload, "ts"),
                agent_id=agent_id,
                wallet=str(_pick(payload, "wallet") or ""),
                vendor=vendor,
                endpoint=str(_pick(payload, "endpoint") or ""),
                chain=str(_pick(payload, "chain") or ""),
                facilitator=str(_pick(payload, "facilitator") or ""),
                tx_ref=tx_ref,
                amount=amount,
                currency=currency,
                amount_jpy=amount_jpy,
                category=category,
                cost_center=cost_center,
                debit_account=debit_account,
                debit_account_name=debit_account_name,
                fx_rate=fx_rate,
                fx_rate_source=str(_pick(payload, "fx_rate_source") or ""),
                fx_fetched_at=str(_pick(payload, "fx_fetched_at") or ""),
                source=raw.source,
                seq=raw.seq,
            )
        except Exception as exc:  # スキーマ違反はイベント単位で落とす
            warn("invalid_event", f"正規化に失敗: {exc}")
            continue

        result.events.append(event)

    result.events.sort(key=lambda e: (e.ts, e.event_id))
    return result
