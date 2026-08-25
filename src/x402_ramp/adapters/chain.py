"""ChainVerifier の実装。

既定は noop（第1フェーズの「ログの amount を信頼する」設計そのまま）。
RPC 照合は差込口スタブ。再org や facilitator 差替による値のズレ検出は本 PoC の範囲外。
"""
from __future__ import annotations

from dataclasses import dataclass

from ..models import NormalizedEvent
from ..ports import ChainVerifier, NotConfigured, VerifyResult, VerifyStatus
from ..settings import missing_env

RPC_ENV = ("CHAIN_RPC_URL",)


@dataclass
class NoopChainVerifier:
    """照合しない。ログの値を信頼する（第1フェーズと同一挙動）。"""

    name: str = "noop"

    def verify(self, event: NormalizedEvent) -> VerifyResult:
        return VerifyResult(
            event_id=event.event_id,
            status=VerifyStatus.SKIPPED,
            tx_ref=event.tx_ref,
            reason="ログの amount を信頼する設計（RPC 照合なし）",
        )


@dataclass
class RpcChainVerifier:
    """オンチェーンの実値と突き合わせる（未実装）。"""

    name: str = "rpc"

    def __post_init__(self) -> None:
        missing = missing_env(RPC_ENV)
        if missing:
            raise NotConfigured(
                "RpcChainVerifier", missing,
                hint="オンチェーン照合は P1 以降の任意項目です。--chain noop が既定です。",
            )

    def verify(self, event: NormalizedEvent) -> VerifyResult:  # pragma: no cover - 未実装
        raise NotImplementedError("RpcChainVerifier.verify は未実装（オンチェーン照合は範囲外）。")


_ = (ChainVerifier,)
