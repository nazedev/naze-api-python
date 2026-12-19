"""
Main Client classes for Naze API (Synchronous & Asynchronous).
"""

import os
import json
import time
import urllib.parse
import urllib.request
import urllib.error
from typing import Any, Dict, List, Optional, Tuple, Union

from .exceptions import (
    NazeError,
    NazeApiError,
    AuthenticationError,
    RateLimitError,
    NazeConnectionError,
)
from .response import NazeResponse
from .services import (
    BaseService,
    AsyncBaseService,
    AuthService,
    AsyncAuthService,
)

# Optional httpx support for modern high-concurrency async/sync
try:
    import httpx
    HAS_HTTPX = True
except ImportError:
    HAS_HTTPX = False

DEFAULT_BASE_URL = "https://naze.dev/api/v1"
DEFAULT_FALLBACK_BASE_URL = "https://nazedev-api.hf.space"
DEFAULT_FALLBACK_COOLDOWN = 60.0
DEFAULT_TIMEOUT = 30.0

# Cloudflare Tunnel / Origin unreachable status codes (530 = Error 1033 Argo Tunnel offline)
_CF_ORIGIN_ERROR_STATUSES = frozenset({520, 521, 522, 523, 524, 525, 526, 530})
# Gateway errors that trigger failover ONLY when response is non-JSON (Cloudflare/Nginx HTML error)
_GATEWAY_HTML_ERROR_STATUSES = frozenset({502, 503, 504})
_DEFAULT_PRIMARY_BASES = frozenset({
    "https://naze.dev/api/v1",
    "https://www.naze.dev/api/v1",
})
_UNSET: Any = object()

CATEGORIES = [
    "ai", "animals", "anime", "bypass", "create", "developer",
    "download", "education", "entertainment", "ephoto360", "finance",
    "games", "geography", "health", "media", "music", "news",
    "other", "photofunia", "primbon", "random", "religion", "search",
    "social", "sports", "text", "textpro", "tools", "upload", "weather",
]


def _normalize_base_url(url: str) -> str:
    return url.strip().rstrip("/")


def _resolve_fallback_base_url(base_url: str, fallback_base_url: Any) -> Optional[str]:
    normalized_primary = _normalize_base_url(base_url)

    # Explicit opt-out via None or empty string
    if fallback_base_url is None or fallback_base_url == "":
        return None

    if fallback_base_url is _UNSET:
        if normalized_primary.lower() in _DEFAULT_PRIMARY_BASES:
            return DEFAULT_FALLBACK_BASE_URL
        return None

    normalized_fallback = _normalize_base_url(str(fallback_base_url))
    if not normalized_fallback or normalized_fallback == normalized_primary:
        return None
    return normalized_fallback


def _get_header_ci(headers: Dict[str, Any], key: str) -> str:
    target = key.lower()
    for k, v in headers.items():
        if str(k).lower() == target and v is not None:
            return str(v)
    return ""


def _should_failover_response(status_code: int, headers: Dict[str, Any]) -> bool:
    if status_code in _CF_ORIGIN_ERROR_STATUSES:
        return True
    if status_code in _GATEWAY_HTML_ERROR_STATUSES:
        content_type = _get_header_ci(headers, "content-type").lower()
        return "application/json" not in content_type
    return False


class Naze:
    """
    Synchronous client for the Naze API with automatic primary-to-fallback failover.

    Usage:
        from naze import Naze

        client = Naze(api_key="your_api_key")
        res = client.download.tiktok(url="https://www.tiktok.com/@user/video/123")
        print(res.data)
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        headers: Optional[Dict[str, str]] = None,
        fallback_base_url: Any = _UNSET,
        fallback_cooldown: float = DEFAULT_FALLBACK_COOLDOWN,
    ):
        self.api_key = api_key or os.environ.get("NAZE_API_KEY")
        self.base_url = _normalize_base_url(base_url)
        self.fallback_base_url = _resolve_fallback_base_url(self.base_url, fallback_base_url)
        self.fallback_cooldown = float(fallback_cooldown) if fallback_cooldown and fallback_cooldown > 0 else 0.0
        self._primary_unhealthy_until: float = 0.0
        self.timeout = timeout
        self.default_headers = {
            "User-Agent": "naze-api-python/2.2.0",
            "Accept": "application/json",
            **(headers or {}),
        }
        if self.api_key:
            self.default_headers["x-api-key"] = self.api_key
            self.default_headers["apikey"] = self.api_key

        # Initialize httpx client if available (no fixed base_url so failover shares pooled connections)
        self._httpx_client = None
        if HAS_HTTPX:
            self._httpx_client = httpx.Client(
                headers=self.default_headers,
                timeout=self.timeout,
                follow_redirects=True,
            )

        # Attach services
        self.auth = AuthService(self)
        self.authentication = self.auth
        for cat in CATEGORIES:
            setattr(self, cat, BaseService(self, cat))

        # Aliases
        self.downloader = self.download
        self.uploader = self.upload

    def _get_ordered_base_urls(self) -> List[str]:
        if not self.fallback_base_url or self.fallback_base_url == self.base_url:
            return [self.base_url]
        if time.monotonic() < self._primary_unhealthy_until:
            return [self.fallback_base_url, self.base_url]
        return [self.base_url, self.fallback_base_url]

    def _mark_primary_unhealthy(self) -> None:
        if self.fallback_cooldown > 0:
            self._primary_unhealthy_until = time.monotonic() + self.fallback_cooldown

    def _mark_primary_healthy(self) -> None:
        self._primary_unhealthy_until = 0.0

    def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> NazeResponse:
        """Execute a raw synchronous HTTP request with automatic failover."""
        clean_path = path if path.startswith("/") else f"/{path}"
        all_headers = {**self.default_headers, **(headers or {})}

        # Filter None from params and ensure api_key is present in query if needed
        query_params = {}
        if params:
            for k, v in params.items():
                if v is not None:
                    query_params[k] = str(v) if isinstance(v, (bool, int, float)) else v
        if self.api_key and "apikey" not in query_params:
            query_params["apikey"] = self.api_key

        candidates = self._get_ordered_base_urls()
        last_conn_err: Optional[Exception] = None

        for idx, candidate_base in enumerate(candidates):
            is_last = idx == len(candidates) - 1
            try:
                if self._httpx_client is not None:
                    status_code, resp_text, resp_headers = self._send_httpx(
                        candidate_base, method, clean_path, query_params, json, data, all_headers
                    )
                else:
                    status_code, resp_text, resp_headers = self._send_urllib(
                        candidate_base, method, clean_path, query_params, json, data, all_headers
                    )
            except NazeConnectionError as exc:
                last_conn_err = exc
                if not is_last:
                    continue
                raise

            if not is_last and _should_failover_response(status_code, resp_headers):
                continue

            if self.fallback_base_url:
                if candidate_base == self.base_url:
                    self._mark_primary_healthy()
                elif (
                    candidate_base == self.fallback_base_url
                    and candidates[0] == self.base_url
                    and not _should_failover_response(status_code, resp_headers)
                ):
                    self._mark_primary_unhealthy()

            return self._handle_response(status_code, resp_text, resp_headers)

        raise last_conn_err or NazeConnectionError("All API origins failed")

    def _send_httpx(
        self,
        base_url: str,
        method: str,
        path: str,
        params: dict,
        json_body: Any,
        data: Any,
        headers: dict,
    ) -> Tuple[int, str, Dict[str, Any]]:
        try:
            resp = self._httpx_client.request(
                method=method.upper(),
                url=f"{base_url}{path}",
                params=params,
                json=json_body,
                data=data,
                headers=headers,
            )
            return resp.status_code, resp.text, dict(resp.headers)
        except httpx.TimeoutException as e:
            raise NazeConnectionError(f"Request timeout after {self.timeout}s: {e}") from e
        except httpx.RequestError as e:
            raise NazeConnectionError(f"Network request failed: {e}") from e

    def _send_urllib(
        self,
        base_url: str,
        method: str,
        path: str,
        params: dict,
        json_body: Any,
        data: Any,
        headers: dict,
    ) -> Tuple[int, str, Dict[str, Any]]:
        full_url = f"{base_url}{path}"
        if params:
            full_url += f"?{urllib.parse.urlencode(params)}"

        body_bytes = None
        req_headers = dict(headers)
        if json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        elif data is not None:
            if isinstance(data, (dict, list)):
                body_bytes = json.dumps(data).encode("utf-8")
                req_headers["Content-Type"] = "application/json"
            elif isinstance(data, str):
                body_bytes = data.encode("utf-8")
            elif isinstance(data, bytes):
                body_bytes = data

        req = urllib.request.Request(full_url, data=body_bytes, headers=req_headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status_code = resp.getcode()
                resp_text = resp.read().decode("utf-8", errors="replace")
                resp_headers = dict(resp.info())
                return status_code, resp_text, resp_headers
        except urllib.error.HTTPError as e:
            err_text = e.read().decode("utf-8", errors="replace")
            return e.code, err_text, dict(e.headers)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise NazeConnectionError(f"Connection failed: {reason}") from e

    def _handle_response(self, status_code: int, text: str, headers: dict) -> NazeResponse:
        try:
            parsed = json.loads(text) if text else {}
        except json.JSONDecodeError:
            parsed = {"raw": text}

        if status_code >= 400:
            msg = parsed.get("message") or parsed.get("error") or f"HTTP {status_code}"
            if isinstance(msg, dict):
                msg = msg.get("message") or str(msg)

            if status_code in (401, 403):
                raise AuthenticationError(msg, status_code=status_code, raw_response=parsed)
            elif status_code == 429:
                retry_after = _get_header_ci(headers, "retry-after")
                retry_sec = int(retry_after) if retry_after and retry_after.isdigit() else None
                raise RateLimitError(msg, status_code=status_code, raw_response=parsed, retry_after=retry_sec)
            raise NazeApiError(msg, status_code=status_code, raw_response=parsed)

        return NazeResponse(parsed, status_code=status_code, headers=headers)

    def get(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> NazeResponse:
        """Execute a GET request."""
        all_params = {**(params or {}), **kwargs}
        return self.request("GET", path, params=all_params, headers=headers)

    def post(
        self,
        path: str,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> NazeResponse:
        """Execute a POST request."""
        if json is None and kwargs:
            json = kwargs
        return self.request("POST", path, json=json, data=data, params=params, headers=headers)

    def close(self):
        """Close underlying HTTP connections."""
        if self._httpx_client is not None:
            self._httpx_client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class AsyncNaze:
    """
    Asynchronous client for the Naze API with automatic primary-to-fallback failover (requires `httpx`).

    Usage:
        import asyncio
        from naze import AsyncNaze

        async def main():
            async with AsyncNaze(api_key="your_api_key") as client:
                res = await client.ai.chat(message="Halo!")
                print(res.data)

        asyncio.run(main())
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        headers: Optional[Dict[str, str]] = None,
        fallback_base_url: Any = _UNSET,
        fallback_cooldown: float = DEFAULT_FALLBACK_COOLDOWN,
    ):
        if not HAS_HTTPX:
            raise ImportError(
                "AsyncNaze requires the 'httpx' package. "
                "Install it with: pip install httpx or pip install naze-api[async]"
            )

        self.api_key = api_key or os.environ.get("NAZE_API_KEY")
        self.base_url = _normalize_base_url(base_url)
        self.fallback_base_url = _resolve_fallback_base_url(self.base_url, fallback_base_url)
        self.fallback_cooldown = float(fallback_cooldown) if fallback_cooldown and fallback_cooldown > 0 else 0.0
        self._primary_unhealthy_until: float = 0.0
        self.timeout = timeout
        self.default_headers = {
            "User-Agent": "naze-api-python/2.2.0",
            "Accept": "application/json",
            **(headers or {}),
        }
        if self.api_key:
            self.default_headers["x-api-key"] = self.api_key
            self.default_headers["apikey"] = self.api_key

        self._httpx_client = httpx.AsyncClient(
            headers=self.default_headers,
            timeout=self.timeout,
            follow_redirects=True,
        )

        # Attach async services
        self.auth = AsyncAuthService(self)
        self.authentication = self.auth
        for cat in CATEGORIES:
            setattr(self, cat, AsyncBaseService(self, cat))

        self.downloader = self.download
        self.uploader = self.upload

    def _get_ordered_base_urls(self) -> List[str]:
        if not self.fallback_base_url or self.fallback_base_url == self.base_url:
            return [self.base_url]
        if time.monotonic() < self._primary_unhealthy_until:
            return [self.fallback_base_url, self.base_url]
        return [self.base_url, self.fallback_base_url]

    def _mark_primary_unhealthy(self) -> None:
        if self.fallback_cooldown > 0:
            self._primary_unhealthy_until = time.monotonic() + self.fallback_cooldown

    def _mark_primary_healthy(self) -> None:
        self._primary_unhealthy_until = 0.0

    async def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> NazeResponse:
        """Execute a raw asynchronous HTTP request with automatic failover."""
        clean_path = path if path.startswith("/") else f"/{path}"
        all_headers = {**self.default_headers, **(headers or {})}

        query_params = {}
        if params:
            for k, v in params.items():
                if v is not None:
                    query_params[k] = str(v) if isinstance(v, (bool, int, float)) else v
        if self.api_key and "apikey" not in query_params:
            query_params["apikey"] = self.api_key

        candidates = self._get_ordered_base_urls()
        last_conn_err: Optional[Exception] = None

        for idx, candidate_base in enumerate(candidates):
            is_last = idx == len(candidates) - 1
            try:
                resp = await self._httpx_client.request(
                    method=method.upper(),
                    url=f"{candidate_base}{clean_path}",
                    params=query_params,
                    json=json,
                    data=data,
                    headers=all_headers,
                )
                status_code = resp.status_code
                resp_text = resp.text
                resp_headers = dict(resp.headers)
            except httpx.TimeoutException as e:
                last_conn_err = NazeConnectionError(f"Request timeout after {self.timeout}s: {e}")
                if not is_last:
                    continue
                raise last_conn_err from e
            except httpx.RequestError as e:
                last_conn_err = NazeConnectionError(f"Network request failed: {e}")
                if not is_last:
                    continue
                raise last_conn_err from e

            if not is_last and _should_failover_response(status_code, resp_headers):
                continue

            if self.fallback_base_url:
                if candidate_base == self.base_url:
                    self._mark_primary_healthy()
                elif (
                    candidate_base == self.fallback_base_url
                    and candidates[0] == self.base_url
                    and not _should_failover_response(status_code, resp_headers)
                ):
                    self._mark_primary_unhealthy()

            return self._handle_response(status_code, resp_text, resp_headers)

        raise last_conn_err or NazeConnectionError("All API origins failed")

    def _handle_response(self, status_code: int, text: str, headers: dict) -> NazeResponse:
        try:
            parsed = json.loads(text) if text else {}
        except json.JSONDecodeError:
            parsed = {"raw": text}

        if status_code >= 400:
            msg = parsed.get("message") or parsed.get("error") or f"HTTP {status_code}"
            if isinstance(msg, dict):
                msg = msg.get("message") or str(msg)

            if status_code in (401, 403):
                raise AuthenticationError(msg, status_code=status_code, raw_response=parsed)
            elif status_code == 429:
                retry_after = _get_header_ci(headers, "retry-after")
                retry_sec = int(retry_after) if retry_after and retry_after.isdigit() else None
                raise RateLimitError(msg, status_code=status_code, raw_response=parsed, retry_after=retry_sec)
            raise NazeApiError(msg, status_code=status_code, raw_response=parsed)

        return NazeResponse(parsed, status_code=status_code, headers=headers)

    async def get(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> NazeResponse:
        """Execute an async GET request."""
        all_params = {**(params or {}), **kwargs}
        return await self.request("GET", path, params=all_params, headers=headers)

    async def post(
        self,
        path: str,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> NazeResponse:
        """Execute an async POST request."""
        if json is None and kwargs:
            json = kwargs
        return await self.request("POST", path, json=json, data=data, params=params, headers=headers)

    async def close(self):
        """Close the underlying async HTTP client."""
        await self._httpx_client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
