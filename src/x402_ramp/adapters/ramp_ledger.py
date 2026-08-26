"""Ramp への取引書込（LedgerSink 実装）。

冪等性は2層で担保する:
  1. ローカルの送信台帳（out/ramp_sent.jsonl）。tx_ref（無ければ event_id）をキーに、
     一度送ったものは再実行でも送らない。
  2. HTTP の Idempotency-Key ヘッダ。台帳が失われた場合の保険。

※ 「外部決済トランザクションを Ramp に直接書き込む」公開エンドポイントは未確認。
   パスとフィールドは config/ramp_api.yaml の transactions で差し替えられるようにしてある。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Optional, Sequence

from ..config import AccountingFormat, RampConfig, load_ramp_config
from ..models import ControlStatus, JournalLine, Side
from ..ports import LedgerSink, NotConfigured, WriteResult
from ..ramp_client import RampApiError, RampClient
from ..settings import get_env, missing_env
from .policy import RAMP_ENV, RAMP_REQUIRED_ENV

logger = logging.getLogger("x402_ramp.ramp_ledger")

SENT_LEDGER = "ramp_sent.jsonl"


@dataclass
class RampLedgerSink:
    """成立した支出を Ramp に書き込む。blocked の行は送らない。"""

    out_dir: Path
    fmt: AccountingFormat
    name: str = "ramp"
    config_dir: Path = Path("config")
    client: Optional[RampClient] = None
    ramp: Optional[RampConfig] = None
    sent_path: Optional[Path] = None
    _sent: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.out_dir = Path(self.out_dir)
        self.config_dir = Path(self.config_dir)
        self.ramp = self.ramp or load_ramp_config(self.config_dir / "ramp_api.yaml")
        self.sent_path = Path(self.sent_path) if self.sent_path else self.out_dir / SENT_LEDGER

        if self.client is None:
            missing = missing_env(RAMP_REQUIRED_ENV)
            if missing:
                raise NotConfigured(
                    "RampLedgerSink", missing,
                    hint=("Ramp の Developer API 資格情報が要ります。既定の接続先は sandbox。"
                          " --ledger file で従来の CSV/JSON 出力に戻せます。"),
                )
            self.client = RampClient(
                base_url=get_env("RAMP_API_BASE", self.ramp.base_url),
                client_id=get_env("RAMP_API_KEY", ""),
                client_secret=get_env("RAMP_API_SECRET", ""),
                token_path=self.ramp.token_path,
                scopes=self.ramp.scopes,
                timeout=self.ramp.timeout_seconds,
                retries=self.ramp.retries,
            )
        self._sent = self._load_sent()

    # --- 送信台帳 -----------------------------------------------------------
    def _load_sent(self) -> dict:
        sent: dict = {}
        if self.sent_path.exists():
            for line in self.sent_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = record.get("idempotency_key")
                if key:
                    sent[key] = record
        return sent

    def _record_sent(self, key: str, line: JournalLine, response) -> None:
        record = {
            "idempotency_key": key,
            "event_id": line.event_id,
            "tx_ref": line.tx_ref,
            "amount": str(line.amount),
            "currency": line.currency,
            "ramp_id": (response or {}).get("id", "") if isinstance(response, dict) else "",
        }
        self._sent[key] = record
        self.sent_path.parent.mkdir(parents=True, exist_ok=True)
        with self.sent_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    # --- ペイロード ---------------------------------------------------------
    def idempotency_key(self, line: JournalLine) -> str:
        return line.tx_ref or line.event_id

    def build_payload(self, line: JournalLine) -> dict:
        multiplier = self.ramp.transactions.amount_multiplier
        amount = (line.amount * multiplier).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return {
            "external_id": line.event_id,
            "amount": int(amount),
            "currency_code": line.currency,
            "merchant_name": line.vendor,
            "transaction_time": line.date,
            "memo": line.memo,
            "accounting": {
                "gl_account_code": line.account,
                "category": line.category,
                "cost_center": line.cost_center,
            },
            "blockchain": {"tx_hash": line.tx_ref} if line.tx_ref else {},
        }

    # --- LedgerSink ---------------------------------------------------------
    def write(self, lines: Sequence[JournalLine]) -> WriteResult:
        written = skipped = 0
        errors: list[str] = []
        for line in lines:
            if line.side is not Side.DEBIT:
                continue                      # 1決済 = 借方1行を Ramp の1取引として送る
            if line.control_status is ControlStatus.BLOCKED:
                skipped += 1                  # 決済していないものは送らない
                continue
            key = self.idempotency_key(line)
            if key in self._sent:
                skipped += 1                  # 送信済み（再実行しても重複しない）
                continue
            try:
                response = self.client.post(
                    self.ramp.transactions.write_path,
                    self.build_payload(line),
                    idempotency_key=key,
                    idempotency_header=self.ramp.transactions.idempotency_header,
                )
            except RampApiError as exc:
                errors.append(f"{line.event_id}: {exc}")
                logger.warning("Ramp への書込に失敗しました（%s）: %s", line.event_id, exc)
                continue
            self._record_sent(key, line, response)
            written += 1
        return WriteResult(sink=self.name, written=written, skipped=skipped,
                           artifacts=[self.sent_path] if written else [], errors=errors)


_ = (LedgerSink, RAMP_ENV)
