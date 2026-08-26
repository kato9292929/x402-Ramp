"""標準ライブラリだけの JSON HTTP クライアント。

外部依存を増やさないため urllib を使う。タイムアウト・リトライ・エラー分類を
1か所に集約し、x402 facilitator / Ramp / 会計ソフトの各アダプタから使い回す。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Mapping, Optional

DEFAULT_TIMEOUT = 15.0
RETRYABLE_STATUS = (429, 500, 502, 503, 504)


class HttpError(RuntimeError):
    """HTTP 4xx/5xx。body には可能ならパース済み JSON が入る。"""

    def __init__(self, status: int, url: str, body: Any = None, message: str = ""):
        self.status = status
        self.url = url
        self.body = body
        super().__init__(message or f"HTTP {status} {url}: {body!r}")


class HttpTimeout(RuntimeError):
    """接続・読み取りのタイムアウト（リトライ後も解消しなかった場合）。"""

    def __init__(self, url: str, timeout: float, attempts: int):
        self.url = url
        self.timeout = timeout
        self.attempts = attempts
        super().__init__(f"timeout after {attempts} attempt(s) ({timeout}s): {url}")


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: Any
    raw: bytes

    def header(self, name: str, default: str = "") -> str:
        lowered = {k.lower(): v for k, v in self.headers.items()}
        return lowered.get(name.lower(), default)


def _decode_body(raw: bytes, content_type: str) -> Any:
    if not raw:
        return None
    if "json" in content_type.lower():
        try:
            return json.loads(raw.decode("utf-8"), parse_float=Decimal)
        except json.JSONDecodeError:
            return raw.decode("utf-8", errors="replace")
    return raw.decode("utf-8", errors="replace")


@dataclass
class JsonHttpClient:
    """JSON API 用の薄いクライアント。

    retries はべき等なリクエスト（GET、および明示的に retry=True を渡した呼び出し）にのみ効く。
    決済の settle のような非べき等な呼び出しは既定でリトライしない。
    """

    base_url: str = ""
    timeout: float = DEFAULT_TIMEOUT
    retries: int = 0
    backoff: float = 0.5
    default_headers: Mapping[str, str] = field(default_factory=dict)
    opener: Any = None

    def url_for(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        if not self.base_url:
            raise ValueError("base_url が未設定です")
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        form: Optional[Mapping[str, str]] = None,
        headers: Optional[Mapping[str, str]] = None,
        retry: Optional[bool] = None,
        expect_status: Optional[tuple[int, ...]] = None,
    ) -> HttpResponse:
        url = self.url_for(path)
        merged = {"Accept": "application/json", **dict(self.default_headers), **dict(headers or {})}
        data: Optional[bytes] = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            merged.setdefault("Content-Type", "application/json")
        elif form is not None:
            data = urllib.parse.urlencode(dict(form)).encode("utf-8")
            merged.setdefault("Content-Type", "application/x-www-form-urlencoded")

        should_retry = (method.upper() == "GET") if retry is None else retry
        attempts = 1 + (self.retries if should_retry else 0)
        last_error: Optional[Exception] = None

        for attempt in range(1, attempts + 1):
            request = urllib.request.Request(url, data=data, method=method.upper())
            for key, value in merged.items():
                request.add_header(key, value)
            try:
                opener = self.opener or urllib.request.urlopen
                with opener(request, timeout=self.timeout) as response:
                    raw = response.read()
                    resp = HttpResponse(
                        status=response.status,
                        headers=dict(response.headers.items()),
                        body=_decode_body(raw, response.headers.get("Content-Type", "")),
                        raw=raw,
                    )
            except urllib.error.HTTPError as exc:
                raw = exc.read()
                resp = HttpResponse(
                    status=exc.code,
                    headers=dict(exc.headers.items()) if exc.headers else {},
                    body=_decode_body(raw, (exc.headers or {}).get("Content-Type", "")),
                    raw=raw,
                )
                if expect_status and resp.status in expect_status:
                    return resp
                if resp.status in RETRYABLE_STATUS and attempt < attempts:
                    time.sleep(self.backoff * attempt)
                    continue
                raise HttpError(resp.status, url, resp.body) from exc
            except (TimeoutError, urllib.error.URLError, OSError) as exc:
                reason = getattr(exc, "reason", exc)
                is_timeout = isinstance(reason, TimeoutError) or isinstance(exc, TimeoutError) or "timed out" in str(reason)
                last_error = exc
                if attempt < attempts:
                    time.sleep(self.backoff * attempt)
                    continue
                if is_timeout:
                    raise HttpTimeout(url, self.timeout, attempts) from exc
                raise HttpError(0, url, str(reason), f"接続に失敗しました: {url} ({reason})") from exc

            if expect_status and resp.status not in expect_status:
                raise HttpError(resp.status, url, resp.body)
            return resp

        raise HttpError(0, url, str(last_error))  # pragma: no cover - 到達しない

    def get(self, path: str, **kwargs) -> HttpResponse:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> HttpResponse:
        return self.request("POST", path, **kwargs)
