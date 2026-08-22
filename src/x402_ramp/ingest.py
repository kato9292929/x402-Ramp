"""1. ログ取込: 案1/案6 の決済ログ（JSONL）を読み、生イベントの配列にする。

金額の精度を落とさないため float ではなく Decimal でパースする。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .models import RawEvent


@dataclass
class IngestResult:
    events: list[RawEvent] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    line_count: int = 0

    @property
    def count(self) -> int:
        return len(self.events)


def ingest_jsonl(path: Path | str, *, strict: bool = True) -> IngestResult:
    """JSONL を読み込む。strict=True ならパースエラーで例外。"""
    path = Path(path)
    result = IngestResult()
    with path.open(encoding="utf-8") as fh:
        for seq, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line or line.startswith("//"):
                continue
            result.line_count += 1
            try:
                payload = json.loads(line, parse_float=Decimal)
            except json.JSONDecodeError as exc:
                err = {"source": path.name, "seq": seq, "error": str(exc)}
                if strict:
                    raise ValueError(f"parse error at {path.name}:{seq}: {exc}") from exc
                result.errors.append(err)
                continue
            if not isinstance(payload, dict):
                err = {"source": path.name, "seq": seq, "error": "not a JSON object"}
                if strict:
                    raise ValueError(f"parse error at {path.name}:{seq}: not a JSON object")
                result.errors.append(err)
                continue
            result.events.append(RawEvent(source=path.name, seq=seq, payload=payload))
    return result


def ingest_paths(paths: list[Path | str], *, strict: bool = True) -> IngestResult:
    merged = IngestResult()
    for p in paths:
        r = ingest_jsonl(p, strict=strict)
        merged.events.extend(r.events)
        merged.errors.extend(r.errors)
        merged.line_count += r.line_count
    return merged
