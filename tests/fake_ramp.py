"""Ramp Developer API の契約に対するローカル偽サーバ。

一次情報で確認できた契約だけを実装している:
  POST /developer/v1/token   Basic 認証 + form(grant_type, scope) -> access_token / expires_in
  GET  /developer/v1/...     Bearer 認証、一覧は {"data": [...], "page": {"next": ...}}
  POST /developer/v1/...     Idempotency-Key ヘッダを記録する

sandbox（https://demo-api.ramp.com）にはこの実行環境から到達できないため、
契約テストはこの偽サーバで行う。
"""
from __future__ import annotations

import base64
import json
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

CLIENT_ID = "ramp_client_id"
CLIENT_SECRET = "ramp_client_secret"
TOKEN = "ramp_tok_testonly"


def spend_program(ramp_id: str, name: str, monthly_cents: int, *,
                  interval: str = "MONTHLY", per_tx_cents: Optional[int] = None) -> dict:
    item = {
        "id": ramp_id,
        "display_name": name,
        "restrictions": {
            "interval": interval,
            "limit": {"amount": monthly_cents, "currency_code": "USD"},
        },
    }
    if per_tx_cents is not None:
        item["restrictions"]["transaction_amount_limit"] = {"amount": per_tx_cents, "currency_code": "USD"}
    return item


@dataclass
class FakeRamp:
    pages: dict = field(default_factory=dict)      # path -> [ {data, page} , ... ]
    token_status: int = 200
    token_body: Any = None
    write_status: int = 200
    write_body: Any = field(default_factory=lambda: {"id": "txn_created"})
    delay_seconds: float = 0.0
    requests: list = field(default_factory=list)
    url: str = ""

    def count(self, path_prefix: str) -> int:
        return sum(1 for r in self.requests if r["path"].startswith(path_prefix))

    def posts(self, path_prefix: str) -> list:
        return [r for r in self.requests if r["method"] == "POST" and r["path"].startswith(path_prefix)]


def _handler(state: FakeRamp):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: Any) -> None:
            raw = json.dumps(body).encode("utf-8") if body is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def _authorized(self) -> bool:
            return self.headers.get("Authorization", "") == f"Bearer {TOKEN}"

        def do_GET(self):
            parsed = urlparse(self.path)
            state.requests.append({"method": "GET", "path": parsed.path,
                                   "query": parse_qs(parsed.query), "body": None,
                                   "headers": dict(self.headers.items())})
            if state.delay_seconds:
                time.sleep(state.delay_seconds)
            if not self._authorized():
                self._send(401, {"error": "unauthorized"})
                return
            pages = state.pages.get(parsed.path)
            if pages is None:
                self._send(404, {"error": "not found"})
                return
            index = int(parse_qs(parsed.query).get("page", ["0"])[0])
            self._send(200, pages[min(index, len(pages) - 1)])

        def do_POST(self):
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b""
            headers = dict(self.headers.items())
            if parsed.path.endswith("/token"):
                state.requests.append({"method": "POST", "path": parsed.path,
                                       "body": parse_qs(raw.decode("utf-8")), "headers": headers})
                expected = "Basic " + base64.b64encode(
                    f"{CLIENT_ID}:{CLIENT_SECRET}".encode("utf-8")).decode("ascii")
                if headers.get("Authorization") != expected:
                    self._send(401, {"error": "invalid_client"})
                    return
                body = state.token_body or {"access_token": TOKEN, "token_type": "bearer",
                                            "expires_in": 864000, "scope": "transactions:read"}
                self._send(state.token_status, body)
                return

            state.requests.append({"method": "POST", "path": parsed.path,
                                   "body": json.loads(raw.decode("utf-8")) if raw else None,
                                   "headers": headers})
            if state.delay_seconds:
                time.sleep(state.delay_seconds)
            if not self._authorized():
                self._send(401, {"error": "unauthorized"})
                return
            self._send(state.write_status, state.write_body)

    return Handler


@contextmanager
def fake_ramp_server(**kwargs):
    state = FakeRamp(**kwargs)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    state.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
