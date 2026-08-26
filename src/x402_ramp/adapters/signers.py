"""SignerPort の実装。

既定は第1フェーズの MockSigner（呼び出し回数を数えるだけ・実署名なし）。
X402Signer は P1 で実装する差込口のスタブで、設定が無ければ NotConfigured を投げる。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from typing import Optional

from ..models import NormalizedEvent
from ..ports import NotConfigured, SignerPort
from ..settings import get_env, missing_env
from ..wrapper import MockSigner
from ..x402_client import (
    Authorizer,
    EthAccountAuthorizer,
    SettlementResult,
    X402PaymentClient,
    X402PaymentError,
)
from ..x402_protocol import DEFAULT_FACILITATOR, DEFAULT_NETWORK, normalize_network

# .env.example に並ぶ変数一式。実際に必須なのは鍵だけで、他は既定値がある。
X402_ENV = ("X402_SIGNER_KEY", "X402_NETWORK", "X402_FACILITATOR_URL")
X402_REQUIRED_ENV = ("X402_SIGNER_KEY",)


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
    """x402 の実署名・実決済（署名 -> /verify -> /settle）。

    既定は Base Sepolia（testnet）＋公開 facilitator。鍵は環境変数からのみ受け取る。
    blocked の決済ではラッパーがここに到達させない（問題B の強制点は P0 のまま）。
    決済に失敗したときは X402PaymentError（SignerError）を投げ、ラッパーが当月累計を戻す。
    """

    name: str = "x402"
    network: str = ""
    facilitator_url: str = ""
    authorizer: Optional[Authorizer] = None
    client: Optional[X402PaymentClient] = None
    settlements: dict = field(default_factory=dict)
    call_count: int = 0
    calls: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.network = normalize_network(self.network or get_env("X402_NETWORK", DEFAULT_NETWORK))
        self.facilitator_url = self.facilitator_url or get_env("X402_FACILITATOR_URL", DEFAULT_FACILITATOR)

        if self.authorizer is None:
            missing = missing_env(X402_REQUIRED_ENV)
            if missing:
                raise NotConfigured(
                    "X402Signer", missing,
                    hint=("testnet の署名鍵が要ります。X402_NETWORK / X402_FACILITATOR_URL は"
                          f" 既定値（{DEFAULT_NETWORK} / {DEFAULT_FACILITATOR}）があります。"
                          " --signer mock なら鍵なしで従来通り動きます。"),
                )
            try:
                self.authorizer = EthAccountAuthorizer(private_key=get_env("X402_SIGNER_KEY", ""))
            except X402PaymentError as exc:
                raise NotConfigured(
                    "X402Signer", ["eth-account"],
                    hint=f"実署名には eth-account が要ります（pip install eth-account）。詳細: {exc.reason}",
                ) from exc

        if self.client is None:
            self.client = X402PaymentClient(
                facilitator_url=self.facilitator_url, network=self.network
            )

    def sign(self, event: NormalizedEvent) -> str:
        """署名して facilitator で確定させ、PAYMENT-SIGNATURE ヘッダ値を返す。"""
        self.call_count += 1
        self.calls.append(event.event_id)
        result: SettlementResult = self.client.pay(event, self.authorizer)
        self.settlements[event.event_id] = result
        return result.payment_header

    @property
    def payer_address(self) -> str:
        return getattr(self.authorizer, "address", "")


_ = (SignerPort,)  # 型の参照を残す（Protocol の実装漏れを目視で追えるように）
