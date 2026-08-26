"""Ramp API クライアント（OAuth2 client_credentials + /developer/v1）。

一次情報で確認できた契約:
  POST {base}/developer/v1/token
    Authorization: Basic base64(client_id:client_secret)
    Content-Type: application/x-www-form-urlencoded
    grant_type=client_credentials&scope=...
    -> {"access_token": "...", "token_type": "bearer", "expires_in": 864000, "scope": "..."}
  以降は Authorization: Bearer <access_token> で /developer/v1/... を叩く。
  sandbox は https://demo-api.ramp.com、本番は https://api.ramp.com。

エンドポイントのパスと応答フィールドは config/ramp_api.yaml で外に出してある
（ポリシー取得・取引書込の正確な仕様は未確認のため）。
"""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from .httpjson import HttpError, HttpTimeout, JsonHttpClient

SANDBOX_BASE = "https://demo-api.ramp.com"
PRODUCTION_BASE = "https://api.ramp.com"
TOKEN_SAFETY_MARGIN = 300  # 秒。期限切れ直前のリクエストを避ける


class RampApiError(RuntimeError):
    """Ramp API 呼び出しの失敗（認証・HTTP・応答不正）。"""


def dig(data: Any, path: str, default: Any = None) -> Any:
    """'restrictions.limit.amount' のようなドット区切りパスで値を取り出す。"""
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return default
    return current


@dataclass
class RampClient:
    """トークンの取得・更新と GET/POST。1インスタンスで1環境（sandbox か本番）。"""

    base_url: str
    client_id: str
    client_secret: str
    token_path: str = "/developer/v1/token"
    scopes: Sequence[str] = ()
    timeout: float = 15.0
    retries: int = 2
    http: Optional[JsonHttpClient] = None
    clock: Any = time.time
    _token: str = field(default="", repr=False)
    _expires_at: float = 0.0

    def __post_init__(self) -> None:
        if self.http is None:
            self.http = JsonHttpClient(base_url=self.base_url, timeout=self.timeout, retries=self.retries)

    @property
    def is_production(self) -> bool:
        return self.base_url.rstrip("/") == PRODUCTION_BASE

    # --- 認証 --------------------------------------------------------------
    def _basic_auth(self) -> str:
        raw = f"{self.client_id}:{self.client_secret}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def access_token(self) -> str:
        now = float(self.clock())
        if self._token and now < self._expires_at:
            return self._token
        form = {"grant_type": "client_credentials"}
        if self.scopes:
            form["scope"] = " ".join(self.scopes)
        try:
            response = self.http.post(
                self.token_path, form=form,
                headers={"Authorization": self._basic_auth()}, retry=True,
            )
        except HttpTimeout as exc:
            raise RampApiError(f"トークン取得がタイムアウトしました: {exc}") from exc
        except HttpError as exc:
            raise RampApiError(f"トークン取得に失敗しました: {exc}") from exc
        body = response.body if isinstance(response.body, dict) else {}
        token = str(body.get("access_token", ""))
        if not token:
            raise RampApiError(f"access_token が返りませんでした: {body!r}")
        expires_in = float(body.get("expires_in", 3600))
        self._token = token
        self._expires_at = now + max(expires_in - TOKEN_SAFETY_MARGIN, 60)
        return token

    def _auth_headers(self, extra: Optional[dict] = None) -> dict:
        headers = {"Authorization": f"Bearer {self.access_token()}"}
        headers.update(extra or {})
        return headers

    # --- 呼び出し ----------------------------------------------------------
    def get(self, path: str, params: Optional[dict] = None, *, allow_404: bool = False) -> Any:
        query = ""
        if params:
            from urllib.parse import urlencode

            query = "?" + urlencode({k: v for k, v in params.items() if v not in (None, "")})
        try:
            response = self.http.get(f"{path}{query}", headers=self._auth_headers(), retry=True)
        except HttpError as exc:
            if allow_404 and exc.status == 404:
                return None
            raise RampApiError(f"GET {path} に失敗しました: {exc}") from exc
        except HttpTimeout as exc:
            raise RampApiError(f"GET {path} がタイムアウトしました: {exc}") from exc
        return response.body

    def post(self, path: str, body: dict, *, idempotency_key: str = "",
             idempotency_header: str = "Idempotency-Key") -> Any:
        headers = {}
        if idempotency_key:
            headers[idempotency_header] = idempotency_key
        try:
            # 書込はべき等キー付きでも自動リトライしない（重複作成を避ける）
            response = self.http.post(path, json_body=body, headers=self._auth_headers(headers), retry=False)
        except HttpError as exc:
            raise RampApiError(f"POST {path} に失敗しました: {exc}") from exc
        except HttpTimeout as exc:
            raise RampApiError(f"POST {path} がタイムアウトしました: {exc}") from exc
        return response.body

    def paginate(self, path: str, *, items_key: str, next_key: str,
                 page_size_param: str = "page_size", page_size: int = 100,
                 allow_404: bool = False, max_pages: int = 50) -> list[dict]:
        """一覧エンドポイントを最後まで読む。"""
        items: list[dict] = []
        params = {page_size_param: page_size}
        url = path
        for _ in range(max_pages):
            body = self.get(url, params, allow_404=allow_404)
            if body is None:
                return items
            if not isinstance(body, dict):
                raise RampApiError(f"{path} の応答が JSON オブジェクトではありません: {body!r}")
            page = dig(body, items_key, [])
            if isinstance(page, list):
                items.extend([i for i in page if isinstance(i, dict)])
            next_url = dig(body, next_key)
            if not next_url:
                return items
            url, params = str(next_url), None
        return items
