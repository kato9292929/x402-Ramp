"""6. 出力: 仕訳を journal.csv / journal.json に落とす。

CSV の列順・ヘッダ・値の言い換えは accounting_format.yaml だけで決まる。
"""
from __future__ import annotations

import csv
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel

from .config import AccountingFormat
from .models import JournalDocument, JournalLine


# --- 中間ファイル（JSONL） -------------------------------------------------
def write_jsonl(path: Path | str, records: Iterable[BaseModel]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record.model_dump(mode="json"), ensure_ascii=False) + "\n")
    return path


def read_jsonl(path: Path | str, model: type[BaseModel]) -> list[BaseModel]:
    path = Path(path)
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(model.model_validate(json.loads(line, parse_float=Decimal)))
    return out


# --- 会計取込 CSV ----------------------------------------------------------
def _format_value(line: JournalLine, column, fmt: AccountingFormat) -> str:
    raw = getattr(line, column.field, None)
    if raw is None or raw == "":
        return column.default
    if column.field == "amount":
        quant = Decimal(fmt.amount_quantize)
        return str(Decimal(raw).quantize(quant, rounding=ROUND_HALF_UP))
    if column.field == "date":
        return datetime.strptime(str(raw), "%Y-%m-%d").strftime(fmt.date_format)
    value = raw.value if hasattr(raw, "value") else str(raw)
    return column.values.get(value, value)


def filter_lines(lines: Iterable[JournalLine], fmt: AccountingFormat) -> list[JournalLine]:
    allowed = set(fmt.include_statuses)
    return [l for l in lines if l.control_status.value in allowed]


def write_journal_csv(path: Path | str, lines: Iterable[JournalLine], fmt: AccountingFormat) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = filter_lines(lines, fmt)
    with path.open("w", encoding=fmt.encoding, newline="") as fh:
        writer = csv.writer(fh, delimiter=fmt.delimiter, lineterminator="\n")
        writer.writerow(fmt.headers)
        for line in rows:
            writer.writerow([_format_value(line, col, fmt) for col in fmt.columns])
    return path


def write_journal_json(path: Path | str, lines: Iterable[JournalLine]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = JournalDocument(lines=list(lines))
    path.write_text(
        json.dumps(doc.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def write_journal_schema(path: Path | str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(JournalDocument.model_json_schema(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


# --- 検証 ------------------------------------------------------------------
def validate_csv_header(path: Path | str, fmt: AccountingFormat) -> list[str]:
    """取込フォーマットのヘッダ検証。不一致なら例外。"""
    with Path(path).open(encoding=fmt.encoding, newline="") as fh:
        header = next(csv.reader(fh, delimiter=fmt.delimiter))
    if header != fmt.headers:
        raise ValueError(f"CSVヘッダ不一致: expected={fmt.headers} actual={header}")
    return header


def validate_journal_json(path: Path | str) -> JournalDocument:
    """journal.json をスキーマ（pydantic）で検証して返す。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"), parse_float=Decimal)
    return JournalDocument.model_validate(data)


def validate_csv_rows(path: Path | str, fmt: AccountingFormat) -> int:
    """列数・金額列の型（Decimal 変換可能か）・日付書式を検証し、行数を返す。"""
    amount_idx = [i for i, c in enumerate(fmt.columns) if c.field == "amount"]
    date_idx = [i for i, c in enumerate(fmt.columns) if c.field == "date"]
    count = 0
    with Path(path).open(encoding=fmt.encoding, newline="") as fh:
        reader = csv.reader(fh, delimiter=fmt.delimiter)
        next(reader)
        for row_no, row in enumerate(reader, start=2):
            if len(row) != len(fmt.columns):
                raise ValueError(f"列数不一致 (行{row_no}): {len(row)} != {len(fmt.columns)}")
            for i in amount_idx:
                Decimal(row[i])
            for i in date_idx:
                datetime.strptime(row[i], fmt.date_format)
            count += 1
    return count
