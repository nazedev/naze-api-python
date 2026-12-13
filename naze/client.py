"""
Main Client classes for Naze API (Synchronous & Asynchronous).
"""

import os
import json
import urllib.parse
import urllib.request
import urllib.error
from typing import Any, Dict, Optional, Union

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
DEFAULT_TIMEOUT = 30.0

CATEGORIES = [
    "ai", "animals", "anime", "bypass", "create", "developer",
    "download", "education", "entertainment", "ephoto360", "finance",
    "games", "geography", "health", "media", "music", "news",
    "other", "photofunia", "primbon", "random", "religion", "search",
    "social", "sports", "text", "textpro", "tools", "upload", "weather",
]


class Naze:
    """
    Synchronous client for the Naze API.
    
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
    ):
        self.api_key = api_key or os.environ.get("NAZE_API_KEY")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.default_headers = {
            "User-Agent": "naze-api-python/2.1.1",
            "Accept": "application/json",
            **(headers or {}),
        }
        if self.api_key:
            self.default_headers["x-api-key"] = self.api_key
            self.default_headers["apikey"] = self.api_key

        # Initialize httpx client if available
        self._httpx_client = None
        if HAS_HTTPX:
            self._httpx_client = httpx.Client(
                base_url=self.base_url,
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

    def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> NazeResponse:
        """Execute a raw synchronous HTTP request."""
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

        if self._httpx_client is not None:
            return self._request_httpx(method, clean_path, query_params, json, data, all_headers)
        return self._request_urllib(method, clean_path, query_params, json, data, all_headers)

    def _request_httpx(self, method: str, path: str, params: dict, json_body: Any, data: Any, headers: dict) -> NazeResponse:
        try:
            resp = self._httpx_client.request(
                method=method.upper(),
                url=path,
                params=params,
                json=json_body,
                data=data,
                headers=headers,
            )
            return self._handle_response(resp.status_code, resp.text, dict(resp.headers))
        except httpx.TimeoutException as e:
            raise NazeConnectionError(f"Request timeout after {self.timeout}s: {e}") from e
        except httpx.RequestError as e:
            raise NazeConnectionError(f"Network request failed: {e}") from e

    def _request_urllib(self, method: str, path: str, params: dict, json_body: Any, data: Any, headers: dict) -> NazeResponse:
        full_url = f"{self.base_url}{path}"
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
                return self._handle_response(status_code, resp_text, resp_headers)
        except urllib.error.HTTPError as e:
            err_text = e.read().decode("utf-8", errors="replace")
            return self._handle_response(e.code, err_text, dict(e.headers))
        except urllib.error.URLError as e:
            raise NazeConnectionError(f"Connection failed: {e.reason}") from e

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
                retry_after = headers.get("retry-after")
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
    Asynchronous client for the Naze API (requires `httpx`).
    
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
    ):
        if not HAS_HTTPX:
            raise ImportError(
                "AsyncNaze requires the 'httpx' package. "
                "Install it with: pip install httpx or pip install naze-api[async]"
            )

        self.api_key = api_key or os.environ.get("NAZE_API_KEY")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.default_headers = {
            "User-Agent": "naze-api-python/2.1.1",
            "Accept": "application/json",
            **(headers or {}),
        }
        if self.api_key:
            self.default_headers["x-api-key"] = self.api_key
            self.default_headers["apikey"] = self.api_key

        self._httpx_client = httpx.AsyncClient(
            base_url=self.base_url,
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

    async def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> NazeResponse:
        """Execute a raw asynchronous HTTP request."""
        clean_path = path if path.startswith("/") else f"/{path}"
        all_headers = {**self.default_headers, **(headers or {})}

        query_params = {}
        if params:
            for k, v in params.items():
                if v is not None:
                    query_params[k] = str(v) if isinstance(v, (bool, int, float)) else v
        if self.api_key and "apikey" not in query_params:
            query_params["apikey"] = self.api_key

        try:
            resp = await self._httpx_client.request(
                method=method.upper(),
                url=clean_path,
                params=query_params,
                json=json,
                data=data,
                headers=all_headers,
            )
            return self._handle_response(resp.status_code, resp.text, dict(resp.headers))
        except httpx.TimeoutException as e:
            raise NazeConnectionError(f"Request timeout after {self.timeout}s: {e}") from e
        except httpx.RequestError as e:
            raise NazeConnectionError(f"Network request failed: {e}") from e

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
                retry_after = headers.get("retry-after")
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
