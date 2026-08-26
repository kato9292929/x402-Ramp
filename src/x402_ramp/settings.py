"""環境変数の読み取り。鍵・トークンはコードにも config にも置かない。

`.env` があれば読み込む（既に環境変数がある場合はそちらを優先）。外部依存は足さない。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Sequence

DOTENV_DEFAULT = Path(".env")


def load_dotenv(path: Path | str = DOTENV_DEFAULT) -> dict[str, str]:
    """.env を読み、未設定の環境変数だけを補う。読み込んだキーを返す。"""
    path = Path(path)
    loaded: dict[str, str] = {}
    if not path.exists():
        return loaded
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key or not value:
            continue
        loaded[key] = value
        os.environ.setdefault(key, value)
    return loaded


def get_env(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def missing_env(names: Sequence[str]) -> list[str]:
    return [name for name in names if not get_env(name)]
