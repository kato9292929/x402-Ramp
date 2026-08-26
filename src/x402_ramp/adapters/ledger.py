"""LedgerSink の実装。

既定はファイル出力（journal.csv / journal.json / journal.schema.json）。第1フェーズと
バイト単位で同じものを書く。会計ソフト連携（P3）は差込口スタブ。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from itertools import groupby
from pathlib import Path
from typing import Optional, Sequence

from ..config import (
    AccountingApiConfig,
    AccountingFormat,
    AccountingSoftwareConfig,
    load_accounting_api_config,
)
from ..httpjson import HttpError, HttpTimeout, JsonHttpClient
from ..models import ControlStatus, JournalLine, Side
from ..output import (
    filter_lines,
    validate_csv_header,
    validate_csv_rows,
    validate_journal_json,
    write_journal_csv,
    write_journal_json,
    write_journal_schema,
)
from ..ports import LedgerSink, NotConfigured, WriteResult
from ..settings import get_env, missing_env

logger = logging.getLogger("x402_ramp.ledger")

FREEE_ENV = ("FREEE_API_TOKEN", "FREEE_COMPANY_ID")
MF_ENV = ("MF_API_TOKEN", "MF_OFFICE_ID")


@dataclass
class FileLedgerSink:
    """会計取込用のファイルを書き出す（第1フェーズの export と同一挙動）。"""

    out_dir: Path
    fmt: AccountingFormat
    name: str = "file"

    def __post_init__(self) -> None:
        self.out_dir = Path(self.out_dir)

    def write(self, lines: Sequence[JournalLine]) -> WriteResult:
        csv_path = write_journal_csv(self.out_dir / "journal.csv", lines, self.fmt)
        json_path = write_journal_json(self.out_dir / "journal.json", lines)
        schema_path = write_journal_schema(self.out_dir / "journal.schema.json")

        # 書いたものが取込フォーマット・スキーマを満たすことをその場で検証する
        validate_csv_header(csv_path, self.fmt)
        rows = validate_csv_rows(csv_path, self.fmt)
        doc = validate_journal_json(json_path)

        written = len(filter_lines(lines, self.fmt))
        assert rows == written and len(doc.lines) == len(lines)
        return WriteResult(
            sink=self.name,
            written=written,
            skipped=len(lines) - written,
            artifacts=[csv_path, json_path, schema_path],
        )


class AccountingApiError(RuntimeError):
    """会計ソフト API 呼び出しの失敗。"""


@dataclass
class _ApiLedgerSink:
    """会計ソフト API へ仕訳を送る共通処理。

    - 送信単位: per_event（1決済=1仕訳）/ daily_batch（発生日ごと）
    - 再送防止: out/ledger_sent.jsonl に送信済みキーを積む（tx_ref か event_id、日次なら日付）
    - API エラー: out/ の CSV・JSON に退避し、未送信分を out/ledger_unsent.jsonl に記録
    - blocked の行は送らない（決済が成立していないため）

    送信先は sandbox / テスト環境のみを想定している。勘定科目・課税区分の税務的妥当性は
    未確認なので、本番連携の前に税理士確認が要る（README 参照）。
    """

    out_dir: Path
    fmt: AccountingFormat
    name: str = "api"
    config_dir: Path = Path("config")
    env_names: tuple = ()
    adapter_label: str = "ApiLedgerSink"
    api: Optional[AccountingApiConfig] = None
    software: Optional[AccountingSoftwareConfig] = None
    http: Optional[JsonHttpClient] = None
    token: str = ""
    book_id: str = ""
    rounding_warnings: list = field(default_factory=list)
    _sent: dict = field(default_factory=dict)

    # --- 準備 ---------------------------------------------------------------
    def __post_init__(self) -> None:
        self.out_dir = Path(self.out_dir)
        self.config_dir = Path(self.config_dir)
        self.api = self.api or load_accounting_api_config(self.config_dir / "accounting_api.yaml")
        self.software = self.software or self._software_config()

        if self.http is None:
            missing = missing_env(self.env_names)
            if missing:
                raise NotConfigured(
                    self.adapter_label, missing,
                    hint=("会計ソフトのテスト環境トークンが要ります。"
                          " 勘定科目・課税区分の税務確認が済むまで本番連携はしません。"
                          " --ledger file で従来の CSV/JSON 出力に戻せます。"),
                )
            self.token = self.token or get_env(self.env_names[0], "")
            self.book_id = self.book_id or get_env(self.env_names[1], "")
            self.http = JsonHttpClient(
                base_url=self.software.base_url,
                timeout=self.api.timeout_seconds,
                retries=self.api.retries,
                default_headers={"Authorization": f"Bearer {self.token}"},
            )
        self._sent = self._load_sent()

    def _software_config(self) -> AccountingSoftwareConfig:  # pragma: no cover - 具象で上書き
        raise NotImplementedError

    # --- 送信台帳 -----------------------------------------------------------
    @property
    def sent_path(self) -> Path:
        return self.out_dir / self.api.sent_ledger

    @property
    def unsent_path(self) -> Path:
        return self.out_dir / self.api.unsent_ledger

    def _load_sent(self) -> dict:
        sent: dict = {}
        if self.sent_path.exists():
            for raw in self.sent_path.read_text(encoding="utf-8").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if record.get("sink") == self.name and record.get("key"):
                    sent[record["key"]] = record
        return sent

    def _mark_sent(self, key: str, response) -> None:
        record = {
            "sink": self.name,
            "key": key,
            "remote_id": (response or {}).get("id", "") if isinstance(response, dict) else "",
        }
        self._sent[key] = record
        self.sent_path.parent.mkdir(parents=True, exist_ok=True)
        with self.sent_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _mark_unsent(self, key: str, lines: Sequence[JournalLine], error: str) -> None:
        self.unsent_path.parent.mkdir(parents=True, exist_ok=True)
        with self.unsent_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "sink": self.name, "key": key, "error": error,
                "line_ids": [l.line_id for l in lines],
            }, ensure_ascii=False) + "\n")

    # --- 金額 ---------------------------------------------------------------
    def amount_for(self, line: JournalLine) -> tuple[Decimal, str]:
        """(金額, 通貨) を返す。

        送るのは仕訳行の元通貨（USDC）の金額。円換算の記帳レートは第1フェーズから
        一貫して「会計側の運用に従う」としており、本 PoC では確定しない。
        円建てで起票する場合の変換規則は、本番連携の前に決める必要がある（README 参照）。
        """
        quant = Decimal(1).scaleb(-self.software.amount_decimals)
        amount = line.amount.quantize(quant, rounding=ROUND_HALF_UP)
        if amount != line.amount:
            # 端数を黙って落とさない。円建て起票に切り替えるなら amount_decimals と
            # 換算規則をセットで決める必要がある。
            message = (f"{line.line_id}: 金額を {line.amount} -> {amount} に丸めました"
                       f"（{self.name}.amount_decimals={self.software.amount_decimals}）")
            self.rounding_warnings.append(message)
            logger.warning("%s", message)
        return amount, line.currency

    # --- 送信単位 -----------------------------------------------------------
    def _sendable(self, lines: Sequence[JournalLine]) -> list[JournalLine]:
        return [l for l in lines if l.control_status is not ControlStatus.BLOCKED]

    def _groups(self, lines: Sequence[JournalLine]) -> list[tuple[str, list[JournalLine]]]:
        sendable = self._sendable(lines)
        if self.api.send_unit == "daily_batch":
            keyed = sorted(sendable, key=lambda l: (l.date, l.line_id))
            return [(f"{date}", list(group)) for date, group in groupby(keyed, key=lambda l: l.date)]
        keyed = sorted(sendable, key=lambda l: (l.event_id, l.side.value))
        groups = []
        for event_id, group in groupby(keyed, key=lambda l: l.event_id):
            rows = list(group)
            groups.append((rows[0].tx_ref or event_id, rows))
        return groups

    # --- ペイロード（具象で実装） --------------------------------------------
    def build_payload(self, key: str, lines: Sequence[JournalLine]) -> dict:  # pragma: no cover
        raise NotImplementedError

    # --- LedgerSink ---------------------------------------------------------
    def write(self, lines: Sequence[JournalLine]) -> WriteResult:
        written = skipped = 0
        errors: list[str] = []
        artifacts: list[Path] = []
        failed_lines: list[JournalLine] = []

        skipped += len(lines) - len(self._sendable(lines))     # blocked は送らない
        for key, group in self._groups(lines):
            if key in self._sent:
                skipped += len(group)                          # 送信済み（再実行でも重複しない）
                continue
            headers = {}
            if self.software.idempotency_header:
                headers[self.software.idempotency_header] = key
            try:
                response = self.http.post(
                    self.software.journal_path,
                    json_body=self.build_payload(key, group),
                    headers=headers,
                    retry=False,                                # 重複起票を避ける
                )
            except (HttpError, HttpTimeout) as exc:
                message = f"{key}: {exc}"
                errors.append(message)
                failed_lines.extend(group)
                self._mark_unsent(key, group, str(exc))
                logger.warning("%s への送信に失敗しました（%s）", self.adapter_label, message)
                continue
            self._mark_sent(key, response.body)
            written += len(group)

        if written:
            artifacts.append(self.sent_path)
        if failed_lines and self.api.fallback_to_file:
            # API が使えないぶんはファイルに退避する（取り込みは手動でもできる状態を残す）
            fallback = FileLedgerSink(self.out_dir, self.fmt).write(failed_lines)
            artifacts.extend(fallback.artifacts)
            artifacts.append(self.unsent_path)

        return WriteResult(sink=self.name, written=written, skipped=skipped,
                           artifacts=artifacts, errors=errors)


@dataclass
class FreeeLedgerSink(_ApiLedgerSink):
    """freee 会計の振替伝票（POST /api/1/manual_journals）。"""

    name: str = "freee"
    env_names: tuple = FREEE_ENV
    adapter_label: str = "FreeeLedgerSink"

    def _software_config(self) -> AccountingSoftwareConfig:
        return self.api.freee

    def build_payload(self, key: str, lines: Sequence[JournalLine]) -> dict:
        details = []
        for line in lines:
            amount, _currency = self.amount_for(line)
            details.append({
                "entry_side": line.side.value,                 # debit / credit
                self.software.account_field: line.account,
                "tax_code": self.software.tax_code,
                "amount": int(amount) if self.software.amount_decimals == 0 else str(amount),
                "description": line.memo,
                "segment_1_tag_code": line.cost_center,
            })
        return {
            "company_id": self.book_id,
            "issue_date": lines[0].date,
            "adjustment": self.software.adjustment,
            "details": details,
            "ref_number": key,
        }


@dataclass
class MfLedgerSink(_ApiLedgerSink):
    """マネーフォワード クラウド会計Plus の仕訳。

    公式仕様が非公開のため、パス・項目名は config/accounting_api.yaml で差し替える前提。
    """

    name: str = "mf"
    env_names: tuple = MF_ENV
    adapter_label: str = "MfLedgerSink"

    def _software_config(self) -> AccountingSoftwareConfig:
        return self.api.mf

    def build_payload(self, key: str, lines: Sequence[JournalLine]) -> dict:
        items = []
        for line in lines:
            amount, currency = self.amount_for(line)
            items.append({
                "side": line.side.value,
                self.software.account_field: line.account,
                "tax_category": self.software.tax_code,
                "amount": int(amount) if self.software.amount_decimals == 0 else str(amount),
                "currency": currency,
                "department": line.cost_center,
                "description": line.memo,
            })
        return {
            "office_id": self.book_id,
            "recognized_at": lines[0].date,
            "external_id": key,
            "items": items,
        }


_ = (LedgerSink,)
