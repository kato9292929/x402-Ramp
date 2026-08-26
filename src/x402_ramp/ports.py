"""4つのモック境界の差込口（ポート）定義。

第1フェーズで「モック境界」と呼んでいたものを、実装差替え可能なインターフェイスにする。
ここには型と結果オブジェクトだけを置き、具体実装は adapters/ に入れる。

  SignerPort    署名（x402 の PAYMENT-SIGNATURE 生成）
  PolicySource  支出統制ルールの供給元（config / Ramp）
  LedgerSink    会計台帳の書き出し先（ファイル / 会計ソフトAPI）
  ChainVerifier オンチェーン照合（noop / RPC）

判定ロジック（統制ルール・仕訳生成・突合）はポート化の対象外。第2フェーズが足すのは
「入出力の相手」だけで、計算は第1フェーズ確定分を変更しない。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Optional, Protocol, Sequence, runtime_checkable

from .config import Rules
from .models import JournalLine, NormalizedEvent


class NotConfigured(RuntimeError):
    """実接続アダプタに必要な設定（鍵・エンドポイント）が無い。

    既定経路（mock/config/file/noop）では決して発生しない。
    """

    def __init__(self, adapter: str, missing: Sequence[str], hint: str = ""):
        self.adapter = adapter
        self.missing = list(missing)
        detail = ", ".join(self.missing)
        message = f"{adapter}: 必要な設定が未指定です（{detail}）。.env.example を参照して環境変数を設定してください。"
        if hint:
            message = f"{message} {hint}"
        super().__init__(message)


class SignerError(RuntimeError):
    """署名・決済の失敗（署名失敗 / タイムアウト / 残高不足など）。

    統制違反ではない。ラッパーはこれを捕まえて「決済が起きなかった」ものとして扱い、
    統制エンジンの当月累計から戻す。
    """

    def __init__(self, kind: str, reason: str, event_id: str = ""):
        self.kind = kind
        self.reason = reason
        self.event_id = event_id
        super().__init__(f"[{kind}] {reason}")


# --- 結果オブジェクト ------------------------------------------------------
@dataclass(frozen=True)
class WriteResult:
    """LedgerSink の書き出し結果。"""

    sink: str
    written: int = 0
    skipped: int = 0
    artifacts: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class VerifyStatus(str, Enum):
    VERIFIED = "verified"      # オンチェーンの値とログが一致
    MISMATCH = "mismatch"      # 一致しない（突合で検出したいずれ）
    UNVERIFIABLE = "unverifiable"  # tx_ref が無い等で照合できない
    SKIPPED = "skipped"        # 照合を行わない（noop）


@dataclass(frozen=True)
class VerifyResult:
    event_id: str
    status: VerifyStatus
    tx_ref: str = ""
    observed_amount: Optional[Decimal] = None
    reason: str = ""

    @property
    def is_problem(self) -> bool:
        return self.status is VerifyStatus.MISMATCH


# --- ポート ---------------------------------------------------------------
@runtime_checkable
class SignerPort(Protocol):
    """x402 の署名境界。blocked の決済ではラッパーがここに到達させない（問題B の強制点）。"""

    name: str

    def sign(self, event: NormalizedEvent) -> str:
        """PAYMENT-SIGNATURE 相当の文字列を返す。"""


@runtime_checkable
class PolicySource(Protocol):
    """支出統制ルールの供給元。"""

    name: str

    def load(self) -> Rules:
        """統制エンジンに渡す Rules を返す。"""


@runtime_checkable
class LedgerSink(Protocol):
    """会計台帳の書き出し先。"""

    name: str

    def write(self, lines: Sequence[JournalLine]) -> WriteResult:
        """仕訳行を書き出す。冪等であること（同じ入力を二度書かない）。"""


@runtime_checkable
class ChainVerifier(Protocol):
    """オンチェーン照合。"""

    name: str

    def verify(self, event: NormalizedEvent) -> VerifyResult:
        """決済イベントをオンチェーンの実値と照合する。"""


__all__ = [
    "NotConfigured",
    "SignerError",
    "WriteResult",
    "VerifyStatus",
    "VerifyResult",
    "SignerPort",
    "PolicySource",
    "LedgerSink",
    "ChainVerifier",
]
