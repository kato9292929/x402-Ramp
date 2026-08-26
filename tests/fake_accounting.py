"""会計ソフト API のテスト用サーバ（freee / MF 共用）。

freee 会計は POST /api/1/manual_journals（振替伝票）に Bearer トークンで送る契約。
MF クラウド会計Plus は公式仕様が非公開のため、パス・項目名は config で差し替える前提の暫定値。
どちらも sandbox / テスト環境にしか送らないので、ここでは同じ偽サーバで両方を受ける。
"""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOKEN = "test_token_only"


@dataclass
class FakeAccounting:
    status: int = 201
    response: Any = field(default_factory=lambda: {"id": 12345})
    requests: list = field(default_factory=list)
    url: str = ""

    def posts(self, path_prefix: str = "") -> list:
        return [r for r in self.requests if r["path"].startswith(path_prefix)]


def _handler(state: FakeAccounting):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b""
            state.requests.append({
                "path": self.path,
                "body": json.loads(raw.decode("utf-8")) if raw else None,
                "headers": dict(self.headers.items()),
            })
            body = json.dumps(state.response).encode("utf-8")
            self.send_response(state.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@contextmanager
def fake_accounting_server(**kwargs):
    state = FakeAccounting(**kwargs)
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
