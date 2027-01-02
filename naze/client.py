"""
Main Client classes for Naze API (Synchronous & Asynchronous).
Supports full binary media input/output, structured error/success handling,
and write-safe primary-to-fallback failover.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple, Union

from .exceptions import (
    AuthenticationError,
    NazeApiError,
    NazeConnectionError,
    NazeTimeoutError,
    NotFoundError,
    RateLimitError,
    UpstreamError,
    ValidationError,
)
from .media import (
    encode_multipart_formdata,
    is_binary_content_type,
    is_json_content_type,
    normalize_json_payload,
    prepare_files_dict,
)
from .response import NazeResponse
from .services import (
    AsyncAuthService,
    AsyncBaseService,
    AsyncUploadService,
    AuthService,
    BaseService,
    UploadService,
)

try:
    import httpx
    HAS_HTTPX = True
except ImportError:
    HAS_HTTPX = False

DEFAULT_BASE_URL = "https://naze.dev/api/v1"
DEFAULT_FALLBACK_BASE_URL = "https://nazedev-api.hf.space"
DEFAULT_FALLBACK_COOLDOWN = 60.0
DEFAULT_TIMEOUT = 60.0

_CF_ORIGIN_ERROR_STATUSES = frozenset({520, 521, 522, 523, 524, 525, 526, 530})
_GATEWAY_HTML_ERROR_STATUSES = frozenset({502, 503, 504})
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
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


def _is_cloudflare_json_error(parsed: Any) -> bool:
    if not isinstance(parsed, dict):
        return False
    # Never failover a genuine Naze API backend JSON error envelope
    if isinstance(parsed.get("success"), bool):
        return False
    if parsed.get("cloudflare_error") is True:
        return True
    err_type = parsed.get("type")
    if isinstance(err_type, str) and "developers.cloudflare.com" in err_type.lower():
        return True
    if isinstance(parsed.get("ray_id"), str) and (
        parsed.get("error_category") in ("origin", "cloudflare")
        or isinstance(parsed.get("error_name"), str)
    ):
        return True
    return False


def _should_failover_response(
    status_code: int,
    headers: Dict[str, Any],
    raw_bytes: Optional[bytes] = None,
) -> bool:
    if status_code in _CF_ORIGIN_ERROR_STATUSES:
        return True
    if status_code in _GATEWAY_HTML_ERROR_STATUSES:
        content_type = _get_header_ci(headers, "content-type")
        if not is_json_content_type(content_type):
            return True
        if raw_bytes:
            try:
                parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return True
            return _is_cloudflare_json_error(parsed)
    return False


def _serialize_query_params(
    params: Optional[Dict[str, Any]], api_key: Optional[str]
) -> Dict[str, Any]:
    query_params: Dict[str, Any] = {}
    if params:
        for k, v in params.items():
            if v is None:
                continue
            if isinstance(v, bool):
                query_params[k] = "true" if v else "false"
            elif isinstance(v, (int, float)):
                query_params[k] = str(v)
            else:
                query_params[k] = v
    if api_key and "apikey" not in query_params:
        query_params["apikey"] = api_key
    return query_params


def _raise_api_error(status_code: int, parsed: Any, headers: Dict[str, Any]) -> None:
    x_upstream_raw = _get_header_ci(headers, "x-upstream-status").strip()
    x_upstream = int(x_upstream_raw) if x_upstream_raw.isdigit() and len(x_upstream_raw) == 3 else None

    body_code = None
    if isinstance(parsed, dict) and isinstance(parsed.get("code"), int) and parsed["code"] >= 400:
        body_code = parsed["code"]

    upstream_status = x_upstream or (body_code if body_code and body_code != status_code else None)
    effective_status = upstream_status or status_code

    err_code: Optional[str] = None
    target: Optional[str] = None
    details: List[Dict[str, Any]] = []
    request_id: Optional[str] = None
    msg: Optional[str] = None

    if isinstance(parsed, dict):
        raw_err = parsed.get("error")
        if isinstance(raw_err, dict):
            err_code = raw_err.get("code")
            target = raw_err.get("target")
            if isinstance(raw_err.get("details"), list):
                details = raw_err["details"]
            msg = parsed.get("message") or raw_err.get("message")
        elif isinstance(raw_err, str):
            msg = parsed.get("message") or raw_err
            if raw_err.isupper() and "_" in raw_err:
                err_code = raw_err
        else:
            msg = parsed.get("message") or parsed.get("detail") or parsed.get("title")

        if not msg:
            msg = parsed.get("detail") or parsed.get("title")

        meta = parsed.get("meta")
        if isinstance(meta, dict) and isinstance(meta.get("requestId"), str):
            request_id = meta["requestId"]

    if not msg or not isinstance(msg, str):
        msg = f"HTTP {effective_status}"

    common = dict(
        status_code=status_code,
        code=err_code,
        raw_response=parsed,
        upstream_status=upstream_status,
        target=target,
        details=details,
        request_id=request_id,
        headers=headers,
    )

    if status_code in (400, 422):
        raise ValidationError(msg, **common)
    if status_code in (401, 403):
        raise AuthenticationError(msg, **common)
    if status_code == 404:
        raise NotFoundError(msg, **common)
    if status_code == 429:
        retry_after = _get_header_ci(headers, "retry-after").strip()
        retry_sec = int(retry_after) if retry_after.isdigit() else None
        raise RateLimitError(
            msg,
            status_code=status_code,
            code=err_code or "RATE_LIMIT_EXCEEDED",
            raw_response=parsed,
            retry_after=retry_sec,
            upstream_status=upstream_status,
            target=target,
            details=details,
            request_id=request_id,
            headers=headers,
        )
    if effective_status in (502, 503, 504):
        raise UpstreamError(msg, **common)
    raise NazeApiError(msg, **common)


def _build_response_or_raise(
    status_code: int,
    payload: Union[bytes, str],
    headers: Dict[str, Any],
) -> NazeResponse:
    content_type = _get_header_ci(headers, "content-type")
    content_disposition = _get_header_ci(headers, "content-disposition")
    raw_bytes = payload if isinstance(payload, bytes) else payload.encode("utf-8")

    # Binary media success response -> keep raw bytes 100% intact
    if status_code < 400 and is_binary_content_type(content_type, content_disposition):
        return NazeResponse(
            data=raw_bytes,
            status_code=status_code,
            headers=headers,
            content=raw_bytes,
            content_type=content_type,
            is_media=True,
        )

    text = payload if isinstance(payload, str) else raw_bytes.decode("utf-8", errors="replace")
    parsed: Any
    if text:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = {"raw": text}
    else:
        parsed = {}

    if status_code >= 400:
        _raise_api_error(status_code, parsed, headers)

    # Defensive check: reject explicit { "success": false } payloads even on HTTP 200
    if isinstance(parsed, dict) and parsed.get("success") is False:
        _raise_api_error(status_code, parsed, headers)

    return NazeResponse(
        data=parsed,
        status_code=status_code,
        headers=headers,
        content=raw_bytes,
        content_type=content_type or "application/json",
        is_media=False,
    )


class Naze:
    """
    Synchronous client for the Naze API with full media I/O and automatic origin failover.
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
            "User-Agent": "naze-api-python/2.3.1",
            "Accept": "application/json, */*;q=0.8",
            **(headers or {}),
        }
        if self.api_key:
            self.default_headers["x-api-key"] = self.api_key
            self.default_headers["apikey"] = self.api_key

        self._httpx_client = None
        if HAS_HTTPX:
            self._httpx_client = httpx.Client(
                headers=self.default_headers,
                timeout=self.timeout,
                follow_redirects=True,
            )

        self.auth = AuthService(self)
        self.authentication = self.auth
        for cat in CATEGORIES:
            if cat == "upload":
                setattr(self, cat, UploadService(self))
            else:
                setattr(self, cat, BaseService(self, cat))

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
        files: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> NazeResponse:
        """Execute a raw synchronous HTTP request with media support and write-safe failover."""
        clean_path = path if path.startswith("/") else f"/{path}"
        upper_method = method.upper()
        idempotent = upper_method in _IDEMPOTENT_METHODS
        all_headers = {**self.default_headers, **(headers or {})}
        query_params = _serialize_query_params(params, self.api_key)

        prepared_files = prepare_files_dict(files) if files is not None else None
        prepared_json = normalize_json_payload(json) if json is not None else None

        candidates = self._get_ordered_base_urls()
        last_conn_err: Optional[Exception] = None

        for idx, candidate_base in enumerate(candidates):
            is_last = idx == len(candidates) - 1
            try:
                if self._httpx_client is not None:
                    status_code, resp_bytes, resp_headers = self._send_httpx(
                        candidate_base, upper_method, clean_path, query_params, prepared_json, data, prepared_files, all_headers
                    )
                else:
                    status_code, resp_bytes, resp_headers = self._send_urllib(
                        candidate_base, upper_method, clean_path, query_params, prepared_json, data, prepared_files, all_headers
                    )
            except NazeTimeoutError as exc:
                last_conn_err = exc
                # Write-safety: do not replay timed-out non-idempotent writes
                if not idempotent or is_last:
                    raise
                continue
            except NazeConnectionError as exc:
                last_conn_err = exc
                if not is_last:
                    continue
                raise

            if not is_last and _should_failover_response(status_code, resp_headers, resp_bytes):
                continue

            if self.fallback_base_url:
                if candidate_base == self.base_url:
                    self._mark_primary_healthy()
                elif (
                    candidate_base == self.fallback_base_url
                    and candidates[0] == self.base_url
                    and not _should_failover_response(status_code, resp_headers, resp_bytes)
                ):
                    self._mark_primary_unhealthy()

            return self._handle_response(status_code, resp_bytes, resp_headers)

        raise last_conn_err or NazeConnectionError("All API origins failed")

    def _send_httpx(
        self,
        base_url: str,
        method: str,
        path: str,
        params: dict,
        json_body: Any,
        data: Any,
        files: Optional[Dict[str, Tuple[str, bytes, str]]],
        headers: dict,
    ) -> Tuple[int, bytes, Dict[str, Any]]:
        url = f"{base_url}{path}"
        req_headers = dict(headers)
        if files:
            req_headers.pop("Content-Type", None)
            req_headers.pop("content-type", None)
        try:
            kwargs: Dict[str, Any] = {
                "method": method,
                "url": url,
                "params": params,
                "headers": req_headers,
            }
            if files:
                kwargs["files"] = files
                if data is not None:
                    kwargs["data"] = data
            else:
                kwargs["json"] = json_body
                kwargs["data"] = data

            resp = self._httpx_client.request(**kwargs)
            raw_content = getattr(resp, "content", None)
            if not isinstance(raw_content, (bytes, bytearray)):
                raw_content = str(getattr(resp, "text", "") or "").encode("utf-8")
            return resp.status_code, bytes(raw_content), dict(resp.headers)
        except httpx.ConnectTimeout as e:
            # Connection never reached backend -> safe to failover as connection error
            raise NazeConnectionError(f"Connection timeout after {self.timeout}s: {e}", url=url) from e
        except httpx.TimeoutException as e:
            raise NazeTimeoutError(f"Request timeout after {self.timeout}s: {e}", timeout=self.timeout, url=url) from e
        except httpx.RequestError as e:
            raise NazeConnectionError(f"Network request failed: {e}", url=url) from e

    def _send_urllib(
        self,
        base_url: str,
        method: str,
        path: str,
        params: dict,
        json_body: Any,
        data: Any,
        files: Optional[Dict[str, Tuple[str, bytes, str]]],
        headers: dict,
    ) -> Tuple[int, bytes, Dict[str, Any]]:
        full_url = f"{base_url}{path}"
        if params:
            full_url += f"?{urllib.parse.urlencode(params)}"

        body_bytes = None
        req_headers = dict(headers)
        if files:
            form_fields = data if isinstance(data, dict) else (json_body if isinstance(json_body, dict) else None)
            body_bytes, multipart_ct = encode_multipart_formdata(form_fields, files)
            req_headers.pop("content-type", None)
            req_headers["Content-Type"] = multipart_ct
        elif json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        elif data is not None:
            if isinstance(data, (dict, list)):
                body_bytes = json.dumps(data).encode("utf-8")
                req_headers["Content-Type"] = "application/json"
            elif isinstance(data, str):
                body_bytes = data.encode("utf-8")
            elif isinstance(data, (bytes, bytearray)):
                body_bytes = bytes(data)

        req = urllib.request.Request(full_url, data=body_bytes, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status_code = resp.getcode()
                resp_bytes = resp.read()
                resp_headers = dict(resp.info())
                return status_code, resp_bytes, resp_headers
        except urllib.error.HTTPError as e:
            err_bytes = e.read()
            return e.code, err_bytes, dict(e.headers)
        except TimeoutError as e:
            raise NazeTimeoutError(f"Request timeout after {self.timeout}s: {e}", timeout=self.timeout, url=full_url) from e
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, TimeoutError):
                raise NazeTimeoutError(f"Request timeout after {self.timeout}s: {reason}", timeout=self.timeout, url=full_url) from e
            raise NazeConnectionError(f"Connection failed: {reason}", url=full_url) from e

    def _handle_response(
        self, status_code: int, payload: Union[bytes, str], headers: dict
    ) -> NazeResponse:
        return _build_response_or_raise(status_code, payload, headers)

    def get(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute a GET request."""
        all_params = {**(params or {}), **kwargs}
        return self.request("GET", path, params=all_params, headers=headers)

    def post(
        self,
        path: str,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute a POST request (supports JSON, form data, and multipart files)."""
        if json is None and data is None and kwargs:
            if files is not None:
                data = kwargs
            else:
                json = kwargs
        return self.request("POST", path, json=json, data=data, files=files, params=params, headers=headers)

    def close(self) -> None:
        """Close underlying HTTP connections."""
        if self._httpx_client is not None:
            self._httpx_client.close()

    def __enter__(self) -> "Naze":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class AsyncNaze:
    """
    Asynchronous client for the Naze API with full media I/O and automatic origin failover (requires `httpx`).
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
                "Install it with: pip install httpx"
            )

        self.api_key = api_key or os.environ.get("NAZE_API_KEY")
        self.base_url = _normalize_base_url(base_url)
        self.fallback_base_url = _resolve_fallback_base_url(self.base_url, fallback_base_url)
        self.fallback_cooldown = float(fallback_cooldown) if fallback_cooldown and fallback_cooldown > 0 else 0.0
        self._primary_unhealthy_until: float = 0.0
        self.timeout = timeout
        self.default_headers = {
            "User-Agent": "naze-api-python/2.3.1",
            "Accept": "application/json, */*;q=0.8",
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

        self.auth = AsyncAuthService(self)
        self.authentication = self.auth
        for cat in CATEGORIES:
            if cat == "upload":
                setattr(self, cat, AsyncUploadService(self))
            else:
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
        files: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> NazeResponse:
        """Execute a raw asynchronous HTTP request with media support and write-safe failover."""
        clean_path = path if path.startswith("/") else f"/{path}"
        upper_method = method.upper()
        idempotent = upper_method in _IDEMPOTENT_METHODS
        all_headers = {**self.default_headers, **(headers or {})}
        query_params = _serialize_query_params(params, self.api_key)

        prepared_files = prepare_files_dict(files) if files is not None else None
        prepared_json = normalize_json_payload(json) if json is not None else None
        if prepared_files:
            all_headers.pop("Content-Type", None)
            all_headers.pop("content-type", None)

        candidates = self._get_ordered_base_urls()
        last_conn_err: Optional[Exception] = None

        for idx, candidate_base in enumerate(candidates):
            is_last = idx == len(candidates) - 1
            url = f"{candidate_base}{clean_path}"
            try:
                kwargs: Dict[str, Any] = {
                    "method": upper_method,
                    "url": url,
                    "params": query_params,
                    "headers": all_headers,
                }
                if prepared_files:
                    kwargs["files"] = prepared_files
                    if data is not None:
                        kwargs["data"] = data
                else:
                    kwargs["json"] = prepared_json
                    kwargs["data"] = data

                resp = await self._httpx_client.request(**kwargs)
                status_code = resp.status_code
                raw_content = getattr(resp, "content", None)
                if not isinstance(raw_content, (bytes, bytearray)):
                    raw_content = str(getattr(resp, "text", "") or "").encode("utf-8")
                resp_bytes = bytes(raw_content)
                resp_headers = dict(resp.headers)
            except httpx.ConnectTimeout as e:
                last_conn_err = NazeConnectionError(f"Connection timeout after {self.timeout}s: {e}", url=url)
                if not is_last:
                    continue
                raise last_conn_err from e
            except httpx.TimeoutException as e:
                last_conn_err = NazeTimeoutError(f"Request timeout after {self.timeout}s: {e}", timeout=self.timeout, url=url)
                if not idempotent or is_last:
                    raise last_conn_err from e
                continue
            except httpx.RequestError as e:
                last_conn_err = NazeConnectionError(f"Network request failed: {e}", url=url)
                if not is_last:
                    continue
                raise last_conn_err from e

            if not is_last and _should_failover_response(status_code, resp_headers, resp_bytes):
                continue

            if self.fallback_base_url:
                if candidate_base == self.base_url:
                    self._mark_primary_healthy()
                elif (
                    candidate_base == self.fallback_base_url
                    and candidates[0] == self.base_url
                    and not _should_failover_response(status_code, resp_headers, resp_bytes)
                ):
                    self._mark_primary_unhealthy()

            return self._handle_response(status_code, resp_bytes, resp_headers)

        raise last_conn_err or NazeConnectionError("All API origins failed")

    def _handle_response(
        self, status_code: int, payload: Union[bytes, str], headers: dict
    ) -> NazeResponse:
        return _build_response_or_raise(status_code, payload, headers)

    async def get(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute an async GET request."""
        all_params = {**(params or {}), **kwargs}
        return await self.request("GET", path, params=all_params, headers=headers)

    async def post(
        self,
        path: str,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute an async POST request (supports JSON, form data, and multipart files)."""
        if json is None and data is None and kwargs:
            if files is not None:
                data = kwargs
            else:
                json = kwargs
        return await self.request("POST", path, json=json, data=data, files=files, params=params, headers=headers)

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        await self._httpx_client.aclose()

    async def __aenter__(self) -> "AsyncNaze":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
