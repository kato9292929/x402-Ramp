"""x402 の HTTP 契約に対するローカル偽 facilitator / 偽リソースサーバ。

一次情報（coinbase/x402 の specs）に書かれた契約だけを実装している:
  リソース: 402 + PAYMENT-REQUIRED ヘッダ（base64 JSON）
  facilitator: POST /verify, POST /settle, GET /supported

公開 testnet facilitator（https://x402.org/facilitator）はこの実行環境の egress から
到達できないため、契約テストはこの偽サーバで行う。実鍵は不要。
"""
from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

from x402_ramp.x402_protocol import (
    HEADER_PAYMENT_REQUIRED,
    b64_encode_json,
)

TEST_ASSET = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"   # Base Sepolia の USDC
TEST_PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"
TEST_NETWORK = "eip155:84532"
TEST_TX = "0x" + "ab" * 32


def payment_required_body(amount_atomic: str, *, url: str = "https://api.acme-data.example/v1/quotes",
                          network: str = TEST_NETWORK) -> dict:
    return {
        "x402Version": 2,
        "error": "PAYMENT-SIGNATURE header is required",
        "resource": {"url": url, "description": "sample", "mimeType": "application/json"},
        "accepts": [
            {
                "scheme": "exact",
                "network": network,
                "amount": amount_atomic,
                "asset": TEST_ASSET,
                "payTo": TEST_PAY_TO,
                "maxTimeoutSeconds": 60,
                "extra": {"name": "USDC", "version": "2", "assetTransferMethod": "eip3009"},
            }
        ],
        "extensions": {},
    }


@dataclass
class FakeServer:
    """テスト用のサーバ状態。応答は差し替え可能、リクエストは全部記録する。"""

    # dict をそのまま返すか、リクエスト body を受け取る callable で分岐させる
    verify_response: Any = field(default_factory=lambda: {"isValid": True, "payer": "0xPAYER"})
    settle_response: Any = field(default_factory=lambda: {
        "success": True, "transaction": TEST_TX, "network": TEST_NETWORK, "payer": "0xPAYER"})
    required_amount: str = "250000"
    resource_status: int = 402
    verify_status: int = 200
    settle_status: int = 200
    delay_seconds: float = 0.0
    requests: list[dict] = field(default_factory=list)
    url: str = ""

    def count(self, path: str) -> int:
        return sum(1 for r in self.requests if r["path"] == path)

    def last(self, path: str) -> Optional[dict]:
        for record in reversed(self.requests):
            if record["path"] == path:
                return record
        return None


def _handler_factory(state: FakeServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # テスト出力を汚さない
            pass

        def _send(self, status: int, body: Any = None, headers: Optional[dict] = None) -> None:
            raw = b"" if body is None else json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def do_GET(self):
            state.requests.append({"path": self.path, "method": "GET", "body": None})
            if state.delay_seconds:
                time.sleep(state.delay_seconds)
            if self.path.startswith("/supported"):
                self._send(200, {"kinds": [{"x402Version": 2, "scheme": "exact", "network": TEST_NETWORK}],
                                 "extensions": [], "signers": {}})
                return
            # リソースサーバ: 402 + PAYMENT-REQUIRED
            if state.resource_status == 402:
                header = b64_encode_json(payment_required_body(state.required_amount))
                self._send(402, {"error": "payment required"}, {HEADER_PAYMENT_REQUIRED: header})
            else:
                self._send(state.resource_status, {"data": "ok"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b""
            body = json.loads(raw.decode("utf-8")) if raw else None
            state.requests.append({"path": self.path, "method": "POST", "body": body})
            if state.delay_seconds:
                time.sleep(state.delay_seconds)
            if self.path.endswith("/verify"):
                response = state.verify_response
                self._send(state.verify_status, response(body) if callable(response) else response)
            elif self.path.endswith("/settle"):
                response = state.settle_response
                self._send(state.settle_status, response(body) if callable(response) else response)
            else:
                self._send(404, {"error": "not found"})

    return Handler


@contextmanager
def fake_x402_server(**kwargs):
    """偽 facilitator（兼リソースサーバ）を起動する。"""
    state = FakeServer(**kwargs)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_factory(state))
    state.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@dataclass
class FakeAuthorizer:
    """実鍵を使わない署名器。EIP-712 の中身ではなく HTTP 契約を検証するためのもの。"""

    address: str = "0x857b06519E91e3A54538791bDbb0E22373e36b66"
    signature: str = "0x" + "cd" * 65
    calls: list = field(default_factory=list)
    raises: Optional[Exception] = None

    def sign_transfer_authorization(self, authorization, requirements) -> str:
        if self.raises is not None:
            raise self.raises
        self.calls.append((authorization, requirements))
        return self.signature
