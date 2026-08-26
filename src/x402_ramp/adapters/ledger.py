"""LedgerSink の実装。

既定はファイル出力（journal.csv / journal.json / journal.schema.json）。第1フェーズと
バイト単位で同じものを書く。会計ソフト連携（P3）は差込口スタブ。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ..config import AccountingFormat
from ..models import JournalLine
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
from ..settings import missing_env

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


@dataclass
class _ApiLedgerSinkStub:
    """P3 の会計ソフト連携スタブ。API エラー時はファイル出力へフォールバックする設計。"""

    out_dir: Path
    fmt: AccountingFormat
    name: str = "api"
    env_names: tuple[str, ...] = ()
    adapter_label: str = "ApiLedgerSink"

    def __post_init__(self) -> None:
        self.out_dir = Path(self.out_dir)
        missing = missing_env(self.env_names)
        if missing:
            raise NotConfigured(
                self.adapter_label, missing,
                hint="P3（会計ソフト連携）で実装します。--ledger file で従来通り CSV/JSON を出力します。",
            )

    def write(self, lines: Sequence[JournalLine]) -> WriteResult:  # pragma: no cover - P3 で実装
        raise NotImplementedError(
            f"{self.adapter_label}.write は P3（会計ソフト連携）で実装します。"
            " 勘定科目・課税区分の税務確認が済むまで本番連携はしません。"
        )


@dataclass
class FreeeLedgerSink(_ApiLedgerSinkStub):
    name: str = "freee"
    env_names: tuple[str, ...] = FREEE_ENV
    adapter_label: str = "FreeeLedgerSink"


@dataclass
class MfLedgerSink(_ApiLedgerSinkStub):
    name: str = "mf"
    env_names: tuple[str, ...] = MF_ENV
    adapter_label: str = "MfLedgerSink"


_ = (LedgerSink,)
