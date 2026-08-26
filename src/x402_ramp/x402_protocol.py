"""x402 プロトコル v2 の型とエンコーディング。

一次情報: coinbase/x402 リポジトリの仕様書
  - specs/x402-specification-v2.md（Types / Facilitator Interface）
  - specs/transports-v2/http.md（HTTP ヘッダ）
  - specs/schemes/exact/scheme_exact_evm.md（exact + EIP-3009）

HTTP トランスポート:
  402 応答      : PAYMENT-REQUIRED ヘッダに base64(JSON) の PaymentRequired
  クライアント  : PAYMENT-SIGNATURE ヘッダに base64(JSON) の PaymentPayload
  サーバ応答    : PAYMENT-RESPONSE ヘッダに base64(JSON) の SettlementResponse

facilitator:
  POST /verify   -> {isValid, invalidReason?, payer?}
  POST /settle   -> {success, errorReason?, transaction, network, payer?, amount?}
  GET  /supported-> {kinds:[{x402Version, scheme, network}], extensions:[], signers:{}}
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

X402_VERSION = 2
SCHEME_EXACT = "exact"
ASSET_TRANSFER_EIP3009 = "eip3009"

HEADER_PAYMENT_REQUIRED = "PAYMENT-REQUIRED"
HEADER_PAYMENT_SIGNATURE = "PAYMENT-SIGNATURE"
HEADER_PAYMENT_RESPONSE = "PAYMENT-RESPONSE"

# CAIP-2 のネットワーク識別子。人が書く別名も受ける。
NETWORK_ALIASES = {
    "base-sepolia": "eip155:84532",
    "base sepolia": "eip155:84532",
    "basesepolia": "eip155:84532",
    "base": "eip155:8453",
    "base-mainnet": "eip155:8453",
}
DEFAULT_NETWORK = "eip155:84532"          # Base Sepolia（testnet）
DEFAULT_FACILITATOR = "https://x402.org/facilitator"  # 公開 testnet facilitator（APIキー不要）
DEFAULT_ASSET_DECIMALS = 6                # USDC

# facilitator が返す代表的な失敗理由（仕様書の例より）
REASON_INSUFFICIENT_FUNDS = "insufficient_funds"


class X402ProtocolError(RuntimeError):
    """プロトコル層の不整合（ヘッダ壊れ・必須項目欠落など）。"""


def normalize_network(value: str) -> str:
    """'base-sepolia' のような別名を CAIP-2 に正規化する。"""
    if not value:
        return DEFAULT_NETWORK
    key = value.strip().lower()
    return NETWORK_ALIASES.get(key, value.strip())


def chain_id_of(network: str) -> int:
    """CAIP-2（eip155:84532）から EVM chainId を取り出す。"""
    network = normalize_network(network)
    if not network.startswith("eip155:"):
        raise X402ProtocolError(f"EVM ネットワークではありません: {network}")
    try:
        return int(network.split(":", 1)[1])
    except ValueError as exc:
        raise X402ProtocolError(f"chainId を解釈できません: {network}") from exc


def b64_encode_json(data: Any) -> str:
    return base64.b64encode(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode("ascii")


def b64_decode_json(value: str) -> Any:
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise X402ProtocolError(f"base64 として解釈できません: {value[:32]}...") from exc
    try:
        return json.loads(raw.decode("utf-8"), parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise X402ProtocolError("ヘッダの JSON を解釈できません") from exc


def to_atomic_units(amount: Decimal, decimals: int = DEFAULT_ASSET_DECIMALS) -> str:
    """10進金額をトークンの最小単位（文字列）にする。端数が出る場合はエラー。"""
    scaled = amount * (Decimal(10) ** decimals)
    if scaled != scaled.to_integral_value():
        raise X402ProtocolError(f"{amount} は小数点以下 {decimals} 桁で表現できません")
    return str(int(scaled))


def from_atomic_units(value: str, decimals: int = DEFAULT_ASSET_DECIMALS) -> Decimal:
    try:
        return Decimal(value) / (Decimal(10) ** decimals)
    except (InvalidOperation, ValueError) as exc:
        raise X402ProtocolError(f"最小単位の金額を解釈できません: {value!r}") from exc


@dataclass(frozen=True)
class ResourceInfo:
    url: str
    description: str = ""
    mimeType: str = ""

    def to_dict(self) -> dict:
        data = {"url": self.url}
        if self.description:
            data["description"] = self.description
        if self.mimeType:
            data["mimeType"] = self.mimeType
        return data


@dataclass(frozen=True)
class PaymentRequirements:
    """402 応答の accepts[] の1要素。"""

    scheme: str
    network: str
    amount: str
    asset: str
    payTo: str
    maxTimeoutSeconds: int = 60
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "PaymentRequirements":
        missing = [k for k in ("scheme", "network", "amount", "asset", "payTo") if not data.get(k)]
        if missing:
            raise X402ProtocolError(f"PaymentRequirements に必須項目がありません: {missing}")
        return cls(
            scheme=str(data["scheme"]),
            network=normalize_network(str(data["network"])),
            amount=str(data["amount"]),
            asset=str(data["asset"]),
            payTo=str(data["payTo"]),
            maxTimeoutSeconds=int(data.get("maxTimeoutSeconds", 60)),
            extra=dict(data.get("extra") or {}),
        )

    def to_dict(self) -> dict:
        return {
            "scheme": self.scheme,
            "network": self.network,
            "amount": self.amount,
            "asset": self.asset,
            "payTo": self.payTo,
            "maxTimeoutSeconds": self.maxTimeoutSeconds,
            "extra": self.extra,
        }

    @property
    def decimals(self) -> int:
        return int(self.extra.get("decimals", DEFAULT_ASSET_DECIMALS))

    @property
    def asset_name(self) -> str:
        return str(self.extra.get("name", "USDC"))

    @property
    def asset_version(self) -> str:
        return str(self.extra.get("version", "2"))

    @property
    def asset_transfer_method(self) -> str:
        return str(self.extra.get("assetTransferMethod", ASSET_TRANSFER_EIP3009))


@dataclass(frozen=True)
class PaymentRequired:
    """402 応答の本体（PAYMENT-REQUIRED ヘッダの中身）。"""

    x402Version: int
    resource: ResourceInfo
    accepts: list[PaymentRequirements]
    error: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "PaymentRequired":
        accepts = [PaymentRequirements.from_dict(item) for item in (data.get("accepts") or [])]
        if not accepts:
            raise X402ProtocolError("accepts が空です")
        resource = data.get("resource") or {}
        return cls(
            x402Version=int(data.get("x402Version", X402_VERSION)),
            resource=ResourceInfo(
                url=str(resource.get("url", "")),
                description=str(resource.get("description", "")),
                mimeType=str(resource.get("mimeType", "")),
            ),
            accepts=accepts,
            error=str(data.get("error", "")),
        )

    def select(self, *, scheme: str = SCHEME_EXACT, network: str = DEFAULT_NETWORK) -> PaymentRequirements:
        """対応できる (scheme, network) の組を選ぶ。"""
        network = normalize_network(network)
        for item in self.accepts:
            if item.scheme == scheme and item.network == network:
                return item
        available = [(i.scheme, i.network) for i in self.accepts]
        raise X402ProtocolError(
            f"対応可能な支払い方法がありません（要求: {scheme}/{network}, 提示: {available}）"
        )


def decode_payment_required(header_value: str) -> PaymentRequired:
    return PaymentRequired.from_dict(b64_decode_json(header_value))


@dataclass(frozen=True)
class Authorization:
    """EIP-3009 transferWithAuthorization の署名対象パラメータ。"""

    from_: str
    to: str
    value: str
    validAfter: str
    validBefore: str
    nonce: str

    def to_dict(self) -> dict:
        return {
            "from": self.from_,
            "to": self.to,
            "value": self.value,
            "validAfter": self.validAfter,
            "validBefore": self.validBefore,
            "nonce": self.nonce,
        }


@dataclass(frozen=True)
class PaymentPayload:
    """PAYMENT-SIGNATURE ヘッダに載せる本体。"""

    resource: ResourceInfo
    accepted: PaymentRequirements
    signature: str
    authorization: Authorization
    x402Version: int = X402_VERSION

    def to_dict(self) -> dict:
        return {
            "x402Version": self.x402Version,
            "resource": self.resource.to_dict(),
            "accepted": self.accepted.to_dict(),
            "payload": {
                "signature": self.signature,
                "authorization": self.authorization.to_dict(),
            },
        }

    def to_header(self) -> str:
        return b64_encode_json(self.to_dict())


@dataclass(frozen=True)
class VerifyResponse:
    isValid: bool
    invalidReason: str = ""
    payer: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> "VerifyResponse":
        if not isinstance(data, dict):
            raise X402ProtocolError(f"/verify の応答が JSON オブジェクトではありません: {data!r}")
        return cls(
            isValid=bool(data.get("isValid", False)),
            invalidReason=str(data.get("invalidReason", "") or ""),
            payer=str(data.get("payer", "") or ""),
        )


@dataclass(frozen=True)
class SettlementResponse:
    success: bool
    transaction: str = ""
    network: str = ""
    payer: str = ""
    errorReason: str = ""
    amount: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Any) -> "SettlementResponse":
        if not isinstance(data, dict):
            raise X402ProtocolError(f"/settle の応答が JSON オブジェクトではありません: {data!r}")
        return cls(
            success=bool(data.get("success", False)),
            transaction=str(data.get("transaction", "") or ""),
            network=normalize_network(str(data.get("network", "") or "")) if data.get("network") else "",
            payer=str(data.get("payer", "") or ""),
            errorReason=str(data.get("errorReason", "") or ""),
            amount=None if data.get("amount") is None else str(data["amount"]),
        )


def decode_payment_response(header_value: str) -> SettlementResponse:
    return SettlementResponse.from_dict(b64_decode_json(header_value))
