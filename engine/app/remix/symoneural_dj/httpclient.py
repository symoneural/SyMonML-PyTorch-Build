"""Dual-mode HTTP client facade for remix (`httpx` when present, stdlib fallback otherwise)."""
from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

try:
    import httpx as _httpx
except ImportError:  # pragma: no cover - stdlib fallback for minimal runtime venvs
    _httpx = None

if _httpx is not None:
    AsyncClient = _httpx.AsyncClient
    HTTPStatusError = _httpx.HTTPStatusError
    HTTPError = _httpx.HTTPError
    Request = _httpx.Request
    Response = _httpx.Response
    QueryParams = _httpx.QueryParams
    Timeout = _httpx.Timeout

    def version() -> str:
        return _httpx.__version__
else:
    class HTTPError(Exception):
        pass

    class HTTPStatusError(HTTPError):
        def __init__(self, message: str, request: Any = None, response: Any = None):
            super().__init__(message)
            self.request = request
            self.response = response

    class QueryParams(dict):
        def __str__(self) -> str:
            return urllib.parse.urlencode(self, doseq=True)

    class Timeout:
        def __init__(self, timeout: float = 30.0):
            self.timeout = timeout

    class Request:
        def __init__(self, method: str, url: str, headers: dict[str, str] | None = None, content: bytes = b""):
            self.method = method
            self.url = url
            self.headers = headers or {}
            self.content = content

    class Response:
        def __init__(self, status_code: int, content: bytes = b"", headers: dict[str, str] | None = None, request: Request | None = None):
            self.status_code = status_code
            self.content = content
            self.headers = headers or {}
            self.request = request

        @property
        def text(self) -> str:
            return self.content.decode("utf-8", errors="replace")

        def json(self) -> Any:
            return json.loads(self.text)

        def raise_for_status(self) -> "Response":
            if self.status_code >= 400:
                raise HTTPStatusError(f"HTTP {self.status_code}", request=self.request, response=self)
            return self

    class AsyncClient:
        def __init__(self, timeout: float = 30.0, **_kw: Any):
            self.timeout = float(timeout.timeout if isinstance(timeout, Timeout) else timeout)

        async def request(
            self,
            method: str,
            url: str,
            headers: dict[str, str] | None = None,
            params: dict[str, Any] | None = None,
            json: Any = None,
            data: Any = None,
            content: bytes | bytearray | str | None = None,
        ) -> Response:
            import json as _json
            full_url = url
            if params:
                sep = "&" if "?" in url else "?"
                full_url = f"{url}{sep}{urllib.parse.urlencode(params, doseq=True)}"
            req_headers = dict(headers or {})
            body: bytes | None = None
            if content is not None:
                body = content.encode("utf-8") if isinstance(content, str) else bytes(content)
            elif json is not None:
                body = _json.dumps(json).encode("utf-8")
                req_headers.setdefault("Content-Type", "application/json")
            elif isinstance(data, dict):
                body = urllib.parse.urlencode(data).encode("utf-8")
                req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
            elif isinstance(data, (bytes, bytearray)):
                body = bytes(data)

            def _do() -> Response:
                req_obj = Request(method.upper(), full_url, req_headers, body or b"")
                u_req = urllib.request.Request(full_url, data=body, headers=req_headers, method=method.upper())
                try:
                    with urllib.request.urlopen(u_req, timeout=self.timeout) as resp:
                        return Response(resp.status, resp.read(), dict(resp.headers), request=req_obj)
                except urllib.error.HTTPError as err:
                    return Response(err.code, err.read(), dict(err.headers or {}), request=req_obj)
                except urllib.error.URLError as err:
                    raise HTTPError(str(err)) from err

            return await asyncio.to_thread(_do)

        async def get(self, url: str, **kw: Any) -> Response:
            return await self.request("GET", url, **kw)

        async def post(self, url: str, **kw: Any) -> Response:
            return await self.request("POST", url, **kw)

        async def put(self, url: str, **kw: Any) -> Response:
            return await self.request("PUT", url, **kw)

        async def aclose(self) -> None:
            return None

    def version() -> str:
        return "stdlib-urllib-fallback"
