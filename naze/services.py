"""
Category namespaces and service dispatchers for Naze API.
Uses the auto-generated OpenAPI route table for exact paths, HTTP methods, and media handling.
"""

from typing import Any, Dict, Optional, Tuple

from .media import is_media_object, parse_data_uri
from .response import NazeResponse

try:
    from ._routes import ROUTE_REGISTRY, UPLOAD_SERVICES
except ImportError:
    ROUTE_REGISTRY = {}
    UPLOAD_SERVICES = frozenset({
        "v1", "uguuse", "v2", "quax", "v3", "tmpfiles", "v4", "imgbb",
        "v5", "github", "aceimg", "shz", "kappa", "pone", "leopard",
        "uploadee", "top4top",
    })


def _to_endpoint_name(name: str) -> str:
    """Converts Python snake_case method names to API path formats."""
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


def _split_media_kwargs(kwargs: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Separate explicit file/binary upload kwargs from regular fields."""
    files_out: Dict[str, Any] = {}
    fields_out: Dict[str, Any] = {}

    if "files" in kwargs and kwargs["files"] is not None:
        raw_files = kwargs["files"]
        if isinstance(raw_files, dict):
            files_out.update(raw_files)
        else:
            files_out["file"] = raw_files

    for k, v in kwargs.items():
        if k == "files" or v is None:
            continue
        if k == "file":
            files_out["file"] = v
        elif is_media_object(v):
            files_out[k] = v
        else:
            fields_out[k] = v

    return fields_out, files_out


def _resolve_dispatch(
    category: str, name: str, kwargs: Dict[str, Any]
) -> Tuple[str, str, Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """
    Resolve (path, http_method, query_params, json_body, files_dict) cleanly from ROUTE_REGISTRY
    with graceful fallback for uncataloged endpoints.
    """
    reg = ROUTE_REGISTRY.get((category, name))
    if reg is not None:
        full_path, default_method, accepts_multipart, supports_post = reg
    else:
        endpoint_path = _to_endpoint_name(name)
        full_path = f"/{category}/{endpoint_path}" if endpoint_path else f"/{category}"
        default_method = "POST" if category in {"upload", "chat"} else "GET"
        accepts_multipart = category in {"upload", "create", "ai"}
        supports_post = True

    fields, files = _split_media_kwargs(kwargs)

    # If caller passed binary files, use multipart POST
    if files:
        if accepts_multipart or supports_post:
            return full_path, "POST", {}, fields or None, files
        # Fallback to JSON payload with auto base64/Data URI encoding
        merged = {**fields, **files}
        return full_path, "POST", {}, merged, None

    if default_method == "POST":
        return full_path, "POST", {}, fields or None, None

    return full_path, "GET", fields, None, None


class BaseService:
    """Base category namespace for synchronous operations."""

    def __init__(self, client: Any, category: str):
        self._client = client
        self._category = category.strip("/").lower()

    def get(
        self,
        endpoint: str = "",
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute a GET request under this category namespace."""
        path = self._build_path(endpoint)
        all_params = {**(params or {}), **kwargs}
        return self._client.get(path, params=all_params, headers=headers)

    def post(
        self,
        endpoint: str = "",
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute a POST request under this category namespace (supports JSON, form data, and multipart files)."""
        path = self._build_path(endpoint)
        if files is None and "file" in kwargs:
            files = {"file": kwargs.pop("file")}
        if json is None and data is None and kwargs:
            if files is not None:
                data = kwargs
            else:
                json = kwargs
        return self._client.post(path, json=json, data=data, files=files, params=params, headers=headers)

    def _build_path(self, endpoint: str) -> str:
        endpoint = endpoint.strip("/")
        if not endpoint:
            return f"/{self._category}"
        return f"/{self._category}/{endpoint}"

    def __getattr__(self, name: str):
        """Dynamic endpoint dispatching: client.<category>.<endpoint>(**kwargs)"""
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

        def callable_endpoint(**kwargs: Any) -> NazeResponse:
            full_path, method, params, json_body, files = _resolve_dispatch(self._category, name, kwargs)
            if method == "POST":
                if files:
                    return self._client.post(full_path, data=json_body, files=files, params=params or None)
                return self._client.post(full_path, json=json_body, params=params or None)
            return self._client.get(full_path, params=params or None)

        return callable_endpoint


class AsyncBaseService:
    """Base category namespace for asynchronous operations (asyncio)."""

    def __init__(self, client: Any, category: str):
        self._client = client
        self._category = category.strip("/").lower()

    async def get(
        self,
        endpoint: str = "",
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute an async GET request under this category namespace."""
        path = self._build_path(endpoint)
        all_params = {**(params or {}), **kwargs}
        return await self._client.get(path, params=all_params, headers=headers)

    async def post(
        self,
        endpoint: str = "",
        json: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[Any] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> NazeResponse:
        """Execute an async POST request under this category namespace (supports JSON, form data, and multipart files)."""
        path = self._build_path(endpoint)
        if files is None and "file" in kwargs:
            files = {"file": kwargs.pop("file")}
        if json is None and data is None and kwargs:
            if files is not None:
                data = kwargs
            else:
                json = kwargs
        return await self._client.post(path, json=json, data=data, files=files, params=params, headers=headers)

    def _build_path(self, endpoint: str) -> str:
        endpoint = endpoint.strip("/")
        if not endpoint:
            return f"/{self._category}"
        return f"/{self._category}/{endpoint}"

    def __getattr__(self, name: str):
        """Dynamic async endpoint dispatching: await client.<category>.<endpoint>(**kwargs)"""
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

        async def async_callable_endpoint(**kwargs: Any) -> NazeResponse:
            full_path, method, params, json_body, files = _resolve_dispatch(self._category, name, kwargs)
            if method == "POST":
                if files:
                    return await self._client.post(full_path, data=json_body, files=files, params=params or None)
                return await self._client.post(full_path, json=json_body, params=params or None)
            return await self._client.get(full_path, params=params or None)

        return async_callable_endpoint


# --- Specialized Services ---

class UploadService(BaseService):
    """Dedicated synchronous media uploader supporting multipart files, URLs, bytes, Path, and base64 buffers."""

    def __init__(self, client: Any):
        super().__init__(client, "upload")

    def file(
        self,
        service: str,
        file: Any = None,
        *,
        url: Optional[str] = None,
        buffer: Optional[Any] = None,
    ) -> NazeResponse:
        """Upload media to `/upload/{service}` via multipart file, remote URL, or base64/bytes buffer."""
        clean = str(service).strip().lower()
        path = f"/upload/{clean}"
        if file is not None:
            if isinstance(file, str) and not parse_data_uri(file) and file.strip().lower().startswith(("http://", "https://")):
                return self._client.post(path, json={"url": file.strip()})
            return self._client.post(path, files={"file": file})
        if url is not None:
            return self._client.post(path, json={"url": url})
        if buffer is not None:
            return self._client.post(path, json={"buffer": buffer})
        return self._client.post(path, json={})

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")
        clean = name.lower()
        if clean in UPLOAD_SERVICES or clean == "videy":
            def upload_endpoint(file: Any = None, **kwargs: Any) -> NazeResponse:
                if file is not None:
                    return self.file(clean, file)
                if "files" in kwargs and kwargs["files"] is not None:
                    return self._client.post(f"/upload/{clean}", files=kwargs["files"])
                return self._client.post(f"/upload/{clean}", json=kwargs or None)
            return upload_endpoint
        return super().__getattr__(name)


class AsyncUploadService(AsyncBaseService):
    """Dedicated asynchronous media uploader supporting multipart files, URLs, bytes, Path, and base64 buffers."""

    def __init__(self, client: Any):
        super().__init__(client, "upload")

    async def file(
        self,
        service: str,
        file: Any = None,
        *,
        url: Optional[str] = None,
        buffer: Optional[Any] = None,
    ) -> NazeResponse:
        """Upload media asynchronously to `/upload/{service}` via multipart file, remote URL, or buffer."""
        clean = str(service).strip().lower()
        path = f"/upload/{clean}"
        if file is not None:
            if isinstance(file, str) and not parse_data_uri(file) and file.strip().lower().startswith(("http://", "https://")):
                return await self._client.post(path, json={"url": file.strip()})
            return await self._client.post(path, files={"file": file})
        if url is not None:
            return await self._client.post(path, json={"url": url})
        if buffer is not None:
            return await self._client.post(path, json={"buffer": buffer})
        return await self._client.post(path, json={})

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")
        clean = name.lower()
        if clean in UPLOAD_SERVICES or clean == "videy":
            async def upload_endpoint(file: Any = None, **kwargs: Any) -> NazeResponse:
                if file is not None:
                    return await self.file(clean, file)
                if "files" in kwargs and kwargs["files"] is not None:
                    return await self._client.post(f"/upload/{clean}", files=kwargs["files"])
                return await self._client.post(f"/upload/{clean}", json=kwargs or None)
            return upload_endpoint
        return super().__getattr__(name)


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
