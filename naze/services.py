"""
Category namespaces and service dispatchers for Naze API.
"""

from typing import Any, Dict, Optional, Union
from .response import NazeResponse


def _to_endpoint_name(name: str) -> str:
    """Converts Python snake_case method names to API path formats."""
    # Special well-known mappings
    special = {
        "arti_mimpi": "arti-mimpi",
        "hari_baik": "hari-baik",
        "hari_sangar": "hari-sangar",
        "nik_checker": "nik-checker",
        "singkatan_kata": "singkatan-kata",
        "qr_code": "qrcode",
        "clean_url": "cleanurl",
        "short_url": "shorturl",
        "check_ml": "check/ml",
        "verify_key": "verify",
        "verify_api_key": "verify",
    }
    if name in special:
        return special[name]
    return name.replace("_", "-")


class BaseService:
    """Base category namespace for synchronous operations."""

    def __init__(self, client: Any, category: str):
        self._client = client
        self._category = category.strip("/").lower()

    def get(self, endpoint: str = "", params: Optional[Dict[str, Any]] = None, **kwargs) -> NazeResponse:
        """Execute a GET request under this category namespace."""
        path = self._build_path(endpoint)
        all_params = {**(params or {}), **kwargs}
        return self._client.get(path, params=all_params)

    def post(
        self,
        endpoint: str = "",
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> NazeResponse:
        """Execute a POST request under this category namespace."""
        path = self._build_path(endpoint)
        if json is None and kwargs:
            json = kwargs
        return self._client.post(path, json=json, data=data, params=params)

    def _build_path(self, endpoint: str) -> str:
        endpoint = endpoint.strip("/")
        if not endpoint:
            return f"/{self._category}"
        return f"/{self._category}/{endpoint}"

    def __getattr__(self, name: str):
        """Dynamic endpoint dispatching: client.<category>.<endpoint>(**kwargs)"""
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

        endpoint_path = _to_endpoint_name(name)

        def callable_endpoint(**kwargs) -> NazeResponse:
            # If method is traditionally POST (upload, create, ai chat) or user passes body
            post_categories = {"upload", "chat"}
            if self._category in post_categories and "url" not in kwargs:
                return self.post(endpoint_path, json=kwargs)
            # Default to GET with query params
            return self.get(endpoint_path, params=kwargs)

        return callable_endpoint


class AsyncBaseService:
    """Base category namespace for asynchronous operations (asyncio)."""

    def __init__(self, client: Any, category: str):
        self._client = client
        self._category = category.strip("/").lower()

    async def get(self, endpoint: str = "", params: Optional[Dict[str, Any]] = None, **kwargs) -> NazeResponse:
        """Execute an async GET request under this category namespace."""
        path = self._build_path(endpoint)
        all_params = {**(params or {}), **kwargs}
        return await self._client.get(path, params=all_params)

    async def post(
        self,
        endpoint: str = "",
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> NazeResponse:
        """Execute an async POST request under this category namespace."""
        path = self._build_path(endpoint)
        if json is None and kwargs:
            json = kwargs
        return await self._client.post(path, json=json, data=data, params=params)

    def _build_path(self, endpoint: str) -> str:
        endpoint = endpoint.strip("/")
        if not endpoint:
            return f"/{self._category}"
        return f"/{self._category}/{endpoint}"

    def __getattr__(self, name: str):
        """Dynamic async endpoint dispatching: await client.<category>.<endpoint>(**kwargs)"""
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

        endpoint_path = _to_endpoint_name(name)

        async def async_callable_endpoint(**kwargs) -> NazeResponse:
            post_categories = {"upload", "chat"}
            if self._category in post_categories and "url" not in kwargs:
                return await self.post(endpoint_path, json=kwargs)
            return await self.get(endpoint_path, params=kwargs)

        return async_callable_endpoint


# --- Specialized Services ---

class AuthService(BaseService):
    """Authentication and API Key verification service."""

    def __init__(self, client: Any):
        super().__init__(client, "auth")

    def verify(self, api_key: Optional[str] = None) -> NazeResponse:
        """Verify API key validity, active status, scopes, and quota limits."""
        headers = {}
        if api_key:
            headers["x-api-key"] = api_key
        return self._client.get("/auth/verify", headers=headers)


class AsyncAuthService(AsyncBaseService):
    """Async Authentication and API Key verification service."""

    def __init__(self, client: Any):
        super().__init__(client, "auth")

    async def verify(self, api_key: Optional[str] = None) -> NazeResponse:
        """Verify API key validity, active status, scopes, and quota limits asynchronously."""
        headers = {}
        if api_key:
            headers["x-api-key"] = api_key
        return await self._client.get("/auth/verify", headers=headers)
