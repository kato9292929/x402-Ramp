"""x402 の決済クライアント（署名 -> /verify -> /settle）。

責務はこの3つだけ:
  1. 402 応答から PaymentRequirements を取り出す
  2. EIP-3009 の authorization を組み立てて署名する
  3. facilitator に verify / settle を投げ、確定した tx hash を返す

統制判定はここでは一切しない（呼ばれる時点で authorize 済み）。
"""
from __future__ import annotations

import os
import secrets
import time
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Callable, Optional, Protocol, runtime_checkable

from .httpjson import HttpError, HttpTimeout, JsonHttpClient
from .models import NormalizedEvent
from .ports import SignerError
from .x402_protocol import (
    DEFAULT_NETWORK,
    HEADER_PAYMENT_REQUIRED,
    REASON_INSUFFICIENT_FUNDS,
    SCHEME_EXACT,
    X402_VERSION,
    Authorization,
    PaymentPayload,
    PaymentRequired,
    PaymentRequirements,
    ResourceInfo,
    SettlementResponse,
    VerifyResponse,
    X402ProtocolError,
    chain_id_of,
    decode_payment_required,
    normalize_network,
    to_atomic_units,
)


class SettlementErrorKind(str, Enum):
    """失敗の分類。control 側の警告と settlements.jsonl に載る。"""

    SIGNATURE = "signature_failed"
    VERIFICATION = "verification_failed"
    SETTLEMENT = "settlement_failed"
    INSUFFICIENT_FUNDS = "insufficient_funds"
    TIMEOUT = "timeout"
    PROTOCOL = "protocol_error"
    NETWORK = "network_error"


class X402PaymentError(SignerError):
    """決済が成立しなかった。kind で失敗系を分類する。"""

    def __init__(self, kind: SettlementErrorKind, reason: str, event_id: str = ""):
        super().__init__(kind.value, reason, event_id)
        self.kind = kind


@runtime_checkable
class Authorizer(Protocol):
    """EIP-712 署名を行う主体（鍵を持つ側）。"""

    address: str

    def sign_transfer_authorization(
        self, authorization: Authorization, requirements: PaymentRequirements
    ) -> str:
        """0x 始まりの 65 バイト署名を返す。"""


@dataclass
class EthAccountAuthorizer:
    """eth-account を使った実署名。鍵は環境変数からのみ受け取る。

    eth-account は任意依存（pip install 'x402-ramp-accounting-poc[x402]'）。
    未インストールなら明示的にエラーにする。
    """

    private_key: str
    _account: object = field(default=None, repr=False)

    def __post_init__(self) -> None:
        try:
            from eth_account import Account  # type: ignore
        except ImportError as exc:  # pragma: no cover - 環境依存
            raise X402PaymentError(
                SettlementErrorKind.SIGNATURE,
                "eth-account が未インストールです（pip install eth-account）。実署名にはこの依存が要ります。",
            ) from exc
        if not self.private_key:
            raise X402PaymentError(SettlementErrorKind.SIGNATURE, "署名鍵が空です")
        self._account = Account.from_key(self.private_key)

    @property
    def address(self) -> str:  # type: ignore[override]
        return self._account.address  # type: ignore[union-attr]

    def sign_transfer_authorization(
        self, authorization: Authorization, requirements: PaymentRequirements
    ) -> str:
        typed_data = {
            "types": {
                "EIP712Domain": [
                    {"name": "name", "type": "string"},
                    {"name": "version", "type": "string"},
                    {"name": "chainId", "type": "uint256"},
                    {"name": "verifyingContract", "type": "address"},
                ],
                "TransferWithAuthorization": [
                    {"name": "from", "type": "address"},
                    {"name": "to", "type": "address"},
                    {"name": "value", "type": "uint256"},
                    {"name": "validAfter", "type": "uint256"},
                    {"name": "validBefore", "type": "uint256"},
                    {"name": "nonce", "type": "bytes32"},
                ],
            },
            "primaryType": "TransferWithAuthorization",
            "domain": {
                "name": requirements.asset_name,
                "version": requirements.asset_version,
                "chainId": chain_id_of(requirements.network),
                "verifyingContract": requirements.asset,
            },
            "message": {
                "from": authorization.from_,
                "to": authorization.to,
                "value": int(authorization.value),
                "validAfter": int(authorization.validAfter),
                "validBefore": int(authorization.validBefore),
                "nonce": bytes.fromhex(authorization.nonce.removeprefix("0x")),
            },
        }
        try:
            from eth_account import Account  # type: ignore

            signed = Account.sign_typed_data(self.private_key, full_message=typed_data)
        except Exception as exc:  # 署名失敗はすべて signature_failed に寄せる
            raise X402PaymentError(SettlementErrorKind.SIGNATURE, f"EIP-712 署名に失敗しました: {exc}") from exc
        return signed.signature.hex() if str(signed.signature).startswith("0x") else "0x" + signed.signature.hex()


@dataclass(frozen=True)
class SettlementResult:
    """1決済の確定結果。tx_ref への書き戻しと settlements.jsonl の元になる。"""

    event_id: str
    success: bool
    transaction: str = ""
    network: str = ""
    payer: str = ""
    payment_header: str = ""
    error_kind: str = ""
    error_reason: str = ""

    @property
    def tx_hash(self) -> str:
        return self.transaction


def _default_nonce() -> str:
    return "0x" + secrets.token_hex(32)


@dataclass
class X402PaymentClient:
    """x402 の決済フローを実行する。facilitator の HTTP 契約に対して実装している。"""

    facilitator_url: str
    network: str = DEFAULT_NETWORK
    scheme: str = SCHEME_EXACT
    timeout: float = 15.0
    retries: int = 1                      # /verify・/supported などべき等な呼び出しのみ
    validity_window_seconds: int = 300
    clock: Callable[[], int] = lambda: int(time.time())
    nonce_factory: Callable[[], str] = _default_nonce
    client: Optional[JsonHttpClient] = None
    resource_client: Optional[JsonHttpClient] = None

    def __post_init__(self) -> None:
        self.network = normalize_network(self.network)
        if self.client is None:
            self.client = JsonHttpClient(
                base_url=self.facilitator_url, timeout=self.timeout, retries=self.retries
            )
        if self.resource_client is None:
            self.resource_client = JsonHttpClient(timeout=self.timeout, retries=self.retries)

    # --- 1. 402 から要件を得る -------------------------------------------
    def fetch_requirements(self, endpoint: str, event_id: str = "") -> PaymentRequirements:
        try:
            response = self.resource_client.get(endpoint, expect_status=(200, 402))
        except HttpTimeout as exc:
            raise X402PaymentError(SettlementErrorKind.TIMEOUT, str(exc), event_id) from exc
        except HttpError as exc:
            raise X402PaymentError(SettlementErrorKind.NETWORK, str(exc), event_id) from exc
        if response.status != 402:
            raise X402PaymentError(
                SettlementErrorKind.PROTOCOL,
                f"402 が返りませんでした（status={response.status}）。決済不要か、x402 非対応のエンドポイントです。",
                event_id,
            )
        header = response.header(HEADER_PAYMENT_REQUIRED)
        if not header:
            raise X402PaymentError(
                SettlementErrorKind.PROTOCOL, f"{HEADER_PAYMENT_REQUIRED} ヘッダがありません", event_id
            )
        try:
            required: PaymentRequired = decode_payment_required(header)
            return required.select(scheme=self.scheme, network=self.network)
        except X402ProtocolError as exc:
            raise X402PaymentError(SettlementErrorKind.PROTOCOL, str(exc), event_id) from exc

    # --- 2. 署名 -----------------------------------------------------------
    def build_payload(
        self, event: NormalizedEvent, requirements: PaymentRequirements, authorizer: Authorizer
    ) -> PaymentPayload:
        try:
            expected = to_atomic_units(event.amount, requirements.decimals)
        except X402ProtocolError as exc:
            raise X402PaymentError(SettlementErrorKind.PROTOCOL, str(exc), event.event_id) from exc
        if expected != str(requirements.amount):
            # 統制はイベントの金額で判定済み。要求額が違うなら署名しない。
            raise X402PaymentError(
                SettlementErrorKind.PROTOCOL,
                f"要求額と統制済みの金額が一致しません（要求 {requirements.amount} / 承認 {expected}）",
                event.event_id,
            )
        now = int(self.clock())
        authorization = Authorization(
            from_=authorizer.address,
            to=requirements.payTo,
            value=str(requirements.amount),
            validAfter=str(now - 1),
            validBefore=str(now + self.validity_window_seconds),
            nonce=self.nonce_factory(),
        )
        try:
            signature = authorizer.sign_transfer_authorization(authorization, requirements)
        except X402PaymentError:
            raise
        except Exception as exc:
            raise X402PaymentError(
                SettlementErrorKind.SIGNATURE, f"署名に失敗しました: {exc}", event.event_id
            ) from exc
        if not signature:
            raise X402PaymentError(SettlementErrorKind.SIGNATURE, "署名が空です", event.event_id)
        return PaymentPayload(
            resource=ResourceInfo(url=event.endpoint or requirements.payTo),
            accepted=requirements,
            signature=signature,
            authorization=authorization,
        )

    # --- 3. facilitator ----------------------------------------------------
    def _facilitator_call(self, path: str, payload: PaymentPayload,
                          requirements: PaymentRequirements, event_id: str, *, retry: bool) -> dict:
        body = {
            "x402Version": X402_VERSION,
            "paymentPayload": payload.to_dict(),
            "paymentRequirements": requirements.to_dict(),
        }
        try:
            response = self.client.post(path, json_body=body, retry=retry)
        except HttpTimeout as exc:
            raise X402PaymentError(SettlementErrorKind.TIMEOUT, str(exc), event_id) from exc
        except HttpError as exc:
            raise X402PaymentError(
                SettlementErrorKind.NETWORK, f"facilitator {path} が失敗しました: {exc}", event_id
            ) from exc
        if not isinstance(response.body, dict):
            raise X402PaymentError(
                SettlementErrorKind.PROTOCOL, f"facilitator {path} の応答が不正です: {response.body!r}", event_id
            )
        return response.body

    def verify(self, payload: PaymentPayload, requirements: PaymentRequirements, event_id: str = "") -> VerifyResponse:
        body = self._facilitator_call("/verify", payload, requirements, event_id, retry=True)
        return VerifyResponse.from_dict(body)

    def settle(self, payload: PaymentPayload, requirements: PaymentRequirements, event_id: str = "") -> SettlementResponse:
        # settle は非べき等。二重決済を避けるためリトライしない。
        body = self._facilitator_call("/settle", payload, requirements, event_id, retry=False)
        return SettlementResponse.from_dict(body)

    def supported(self) -> dict:
        response = self.client.get("/supported")
        return response.body if isinstance(response.body, dict) else {}

    # --- まとめて実行 -------------------------------------------------------
    def pay(
        self,
        event: NormalizedEvent,
        authorizer: Authorizer,
        requirements: Optional[PaymentRequirements] = None,
    ) -> SettlementResult:
        """署名 -> verify -> settle。失敗は X402PaymentError（呼び出し側で分類して扱う）。"""
        requirements = requirements or self.fetch_requirements(event.endpoint, event.event_id)
        payload = self.build_payload(event, requirements, authorizer)

        verification = self.verify(payload, requirements, event.event_id)
        if not verification.isValid:
            reason = verification.invalidReason or "unknown"
            kind = (SettlementErrorKind.INSUFFICIENT_FUNDS
                    if reason == REASON_INSUFFICIENT_FUNDS else SettlementErrorKind.VERIFICATION)
            raise X402PaymentError(kind, f"facilitator が検証を拒否しました: {reason}", event.event_id)

        settlement = self.settle(payload, requirements, event.event_id)
        if not settlement.success:
            reason = settlement.errorReason or "unknown"
            kind = (SettlementErrorKind.INSUFFICIENT_FUNDS
                    if reason == REASON_INSUFFICIENT_FUNDS else SettlementErrorKind.SETTLEMENT)
            raise X402PaymentError(kind, f"決済が確定しませんでした: {reason}", event.event_id)
        if not settlement.transaction:
            raise X402PaymentError(
                SettlementErrorKind.PROTOCOL, "settle が success なのに transaction が空です", event.event_id
            )

        return SettlementResult(
            event_id=event.event_id,
            success=True,
            transaction=settlement.transaction,
            network=settlement.network or requirements.network,
            payer=settlement.payer or verification.payer or authorizer.address,
            payment_header=payload.to_header(),
        )


def authorizer_from_env(env_key: str = "X402_SIGNER_KEY") -> EthAccountAuthorizer:
    return EthAccountAuthorizer(private_key=os.environ.get(env_key, ""))
