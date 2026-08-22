"""正規化イベント / 仕訳行の型定義（pydantic）。

作業指示書 4章のスキーマをそのまま型にしている。
金額は必ず Decimal で扱う（float を通さない）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

SCHEMA_VERSION = "1.0"


class Side(str, Enum):
    DEBIT = "debit"
    CREDIT = "credit"


class ControlStatus(str, Enum):
    OK = "ok"
    BLOCKED = "blocked"
    FLAGGED = "flagged"


class ViolationMode(str, Enum):
    BLOCK = "block"
    FLAG = "flag"


def _to_utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso_utc(value: datetime) -> str:
    return _to_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


class RawEvent(BaseModel):
    """取込直後の生イベント。payload は加工しない。"""

    model_config = ConfigDict(frozen=True)

    source: str
    seq: int
    payload: dict


class NormalizedEvent(BaseModel):
    """正規化イベント（1決済 = 1レコード）。"""

    model_config = ConfigDict(use_enum_values=False)

    event_id: str
    ts: datetime
    agent_id: str
    wallet: str = ""
    vendor: str
    endpoint: str = ""
    chain: str = ""
    facilitator: str = ""
    tx_ref: str = ""
    amount: Decimal
    currency: str
    amount_jpy: Optional[Decimal] = None

    # 写像の結果（正規化で確定させる）
    category: str
    cost_center: str
    debit_account: str
    debit_account_name: str = ""

    # 参考換算の出所（4章「レート出所と取得時刻を併記」）
    fx_rate: Optional[Decimal] = None
    fx_rate_source: str = ""
    fx_fetched_at: str = ""

    # 由来（監査用）
    source: str = ""
    seq: int = 0

    @field_validator("ts", mode="before")
    @classmethod
    def _normalize_ts(cls, value):
        return _to_utc(value)

    @field_validator("amount", "amount_jpy", "fx_rate", mode="before")
    @classmethod
    def _decimalize(cls, value):
        if value is None or value == "":
            return None
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))

    @field_serializer("ts")
    def _serialize_ts(self, value: datetime, _info) -> str:
        return iso_utc(value)

    @field_serializer("amount", "amount_jpy", "fx_rate")
    def _serialize_decimal(self, value: Optional[Decimal], _info) -> Optional[str]:
        return None if value is None else str(value)

    @property
    def month(self) -> str:
        """UTC 月境界での帰属月（YYYY-MM）。"""
        return _to_utc(self.ts).strftime("%Y-%m")

    @property
    def date(self) -> str:
        return _to_utc(self.ts).strftime("%Y-%m-%d")


class JournalLine(BaseModel):
    """仕訳行（1イベントから借方・貸方の2行）。"""

    model_config = ConfigDict(use_enum_values=False)

    line_id: str
    event_id: str
    date: str
    side: Side
    account: str
    account_name: str = ""
    category: str
    cost_center: str
    amount: Decimal
    currency: str
    memo: str
    tx_ref: str = ""
    control_status: ControlStatus = ControlStatus.OK
    control_rule: str = ""
    control_reason: str = ""
    vendor: str = ""
    agent_id: str = ""
    month: str = ""

    @field_validator("amount", mode="before")
    @classmethod
    def _decimalize(cls, value):
        return value if isinstance(value, Decimal) else Decimal(str(value))

    @field_serializer("amount")
    def _serialize_amount(self, value: Decimal, _info) -> str:
        return str(value)


class JournalDocument(BaseModel):
    """journal.json のトップレベル構造。"""

    schema_version: str = SCHEMA_VERSION
    lines: list[JournalLine]


class Warning_(BaseModel):
    """正規化で出す警告（未知vendor / tx_ref欠落 / 重複 など）。"""

    code: str
    event_id: str = ""
    source: str = ""
    seq: int = 0
    message: str


__all__ = [
    "SCHEMA_VERSION",
    "Side",
    "ControlStatus",
    "ViolationMode",
    "RawEvent",
    "NormalizedEvent",
    "JournalLine",
    "JournalDocument",
    "Warning_",
    "iso_utc",
]
