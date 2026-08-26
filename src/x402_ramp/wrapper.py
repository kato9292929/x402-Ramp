"""5. 事前ブロックのラッパー境界（問題B の強制点）。

x402 クライアントが PAYMENT-SIGNATURE を返す前に統制エンジンを呼ぶ。
blocked のとき署名関数は絶対に呼ばれない。本PoCでは実署名はモック。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .control import ControlEngine, Decision
from .models import ControlStatus, NormalizedEvent
from .ports import SignerError

SignFn = Callable[[NormalizedEvent], str]


def as_sign_fn(signer) -> SignFn:
    """SignerPort（.sign を持つ）と素の Callable のどちらでも受けられるようにする。"""
    sign = getattr(signer, "sign", None)
    return sign if callable(sign) else signer


class PaymentBlocked(RuntimeError):
    def __init__(self, decision: Decision):
        super().__init__(f"blocked by {decision.rule}: {decision.reason}")
        self.decision = decision


@dataclass
class PaymentResult:
    decision: Decision
    signature: Optional[str] = None
    error_kind: str = ""
    error_reason: str = ""

    @property
    def signed(self) -> bool:
        return self.signature is not None

    @property
    def failed(self) -> bool:
        return bool(self.error_kind)


@dataclass
class MockSigner:
    """モック署名器。呼び出し回数を数えるためだけのもの（実署名はしない）。"""

    call_count: int = 0
    calls: list[str] = field(default_factory=list)

    def __call__(self, event: NormalizedEvent) -> str:
        self.call_count += 1
        self.calls.append(event.event_id)
        return f"mock-payment-signature:{event.event_id}"


@dataclass
class X402PaymentWrapper:
    """x402 決済クライアントの手前に置くラッパー。

    authorize() -> ok/blocked を評価し、ok のときだけ sign_fn を呼ぶ。
    Ramp 側（カテゴリ/cost center/上限の支出統制モデル）はここではモック境界で止め、
    実APIへの書き込み・読み取りは行わない。
    """

    engine: ControlEngine
    sign_fn: SignFn

    def __post_init__(self) -> None:
        self._sign = as_sign_fn(self.sign_fn)

    def authorize(self, event: NormalizedEvent) -> Decision:
        """署名前に統制ルールを評価する。累計の更新もここで確定する。"""
        return self.engine.evaluate(event)

    def pay(self, event: NormalizedEvent, *, raise_on_block: bool = False) -> PaymentResult:
        decision = self.authorize(event)
        if decision.status is ControlStatus.BLOCKED:
            # 402 を通さない。署名関数には到達しない。
            if raise_on_block:
                raise PaymentBlocked(decision)
            return PaymentResult(decision=decision, signature=None)
        try:
            signature = self._sign(event)
        except SignerError as exc:
            # 決済が成立しなかった。承認時に足した当月累計を戻す。
            self.engine.rollback(event)
            return PaymentResult(
                decision=decision, signature=None,
                error_kind=exc.kind, error_reason=exc.reason,
            )
        return PaymentResult(decision=decision, signature=signature)
