"""SignerPort の実装。

既定は第1フェーズの MockSigner（呼び出し回数を数えるだけ・実署名なし）。
X402Signer は P1 で実装する差込口のスタブで、設定が無ければ NotConfigured を投げる。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..models import NormalizedEvent
from ..ports import NotConfigured, SignerPort
from ..settings import missing_env
from ..wrapper import MockSigner

X402_ENV = ("X402_SIGNER_KEY", "X402_NETWORK", "X402_FACILITATOR_URL")


@dataclass
class MockSignerAdapter:
    """既存 MockSigner を SignerPort に適合させる薄いアダプタ（挙動は同一）。"""

    name: str = "mock"
    signer: MockSigner = field(default_factory=MockSigner)

    def sign(self, event: NormalizedEvent) -> str:
        return self.signer(event)

    @property
    def call_count(self) -> int:
        return self.signer.call_count

    @property
    def calls(self) -> list[str]:
        return self.signer.calls


@dataclass
class X402Signer:
    """P1: 実際に PAYMENT-SIGNATURE を生成する署名器（未実装）。

    生成そのものは P1 の作業。ここでは差込口として存在し、鍵が無ければ即エラーにする。
    """

    name: str = "x402"

    def __post_init__(self) -> None:
        missing = missing_env(X402_ENV)
        if missing:
            raise NotConfigured(
                "X402Signer", missing,
                hint="P1（testnet 先行）で実装します。--signer mock で従来通り動きます。",
            )

    def sign(self, event: NormalizedEvent) -> str:  # pragma: no cover - P1 で実装
        raise NotImplementedError(
            "X402Signer.sign は P1（x402 実署名・testnet 先行）で実装します。"
        )


_ = (SignerPort,)  # 型の参照を残す（Protocol の実装漏れを目視で追えるように）
