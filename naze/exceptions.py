"""
Exception classes for the Naze API Python SDK.
"""

from typing import Any, Dict, List, Optional


class NazeError(Exception):
    """Base exception for all Naze SDK errors."""
    pass


class NazeApiError(NazeError):
    """
    Raised when Naze API returns a non-2xx status code or an explicit error payload.

    Attributes:
        status_code (int): HTTP wire status code returned by the server.
        upstream_status (int, optional): Original upstream gateway status (e.g. 502/504 from X-Upstream-Status).
        message (str): Clear human-readable error message from the API.
        code (str, optional): Machine-readable error code (e.g. MISSING_REQUIRED_PARAMETER, UPSTREAM_TIMEOUT).
        target (str, optional): Parameter/field that triggered the error, if any.
        details (list): Structured validation/error details from the API.
        request_id (str, optional): Server request trace ID (`meta.requestId`).
        raw_response (Any, optional): Raw deserialized response body.
        headers (dict): Response headers.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        code: Optional[str] = None,
        raw_response: Optional[Any] = None,
        upstream_status: Optional[int] = None,
        target: Optional[str] = None,
        details: Optional[List[Dict[str, Any]]] = None,
        request_id: Optional[str] = None,
        headers: Optional[Dict[str, Any]] = None,
    ):
        effective_status = upstream_status or status_code
        code_part = f" {code}" if code else ""
        meta_parts = []
        if target:
            meta_parts.append(f"target={target}")
        if request_id:
            meta_parts.append(f"request_id={request_id}")
        suffix = f" ({', '.join(meta_parts)})" if meta_parts else ""

        super().__init__(f"[{effective_status}{code_part}] {message}{suffix}")
        self.status_code = status_code
        self.upstream_status = upstream_status
        self.effective_status = effective_status
        self.message = message
        self.code = code or f"HTTP_{effective_status}"
        self.target = target
        self.details = details if isinstance(details, list) else []
        self.request_id = request_id
        self.raw_response = raw_response
        self.headers = headers or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status_code": self.status_code,
            "upstream_status": self.upstream_status,
            "code": self.code,
            "message": self.message,
            "target": self.target,
            "details": self.details,
            "request_id": self.request_id,
        }


class ValidationError(NazeApiError):
    """Raised when request parameters are missing or invalid (HTTP 400 or 422)."""
    pass


class AuthenticationError(NazeApiError):
    """Raised when authentication or authorization fails (HTTP 401 or 403)."""
    pass


class NotFoundError(NazeApiError):
    """Raised when the requested resource or content is not found (HTTP 404)."""
    pass


class RateLimitError(NazeApiError):
    """
    Raised when the client hits a rate limit (HTTP 429 Too Many Requests).

    Attributes:
        retry_after (int, optional): Seconds to wait before retrying.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 429,
        code: Optional[str] = "RATE_LIMIT_EXCEEDED",
        raw_response: Optional[Any] = None,
        retry_after: Optional[int] = None,
        **kwargs: Any,
    ):
        super().__init__(message, status_code=status_code, code=code, raw_response=raw_response, **kwargs)
        self.retry_after = retry_after


class UpstreamError(NazeApiError):
    """Raised when an upstream provider fails or times out (502, 503, 504, or X-Upstream-Status)."""
    pass


class NazeConnectionError(NazeError):
    """Raised when network, connection, or timeout issues occur."""

    def __init__(self, message: str, url: Optional[str] = None):
        super().__init__(message)
        self.url = url


class NazeTimeoutError(NazeConnectionError):
    """Raised when an HTTP request exceeds the configured timeout."""

    def __init__(self, message: str, timeout: Optional[float] = None, url: Optional[str] = None):
        super().__init__(message, url=url)
        self.timeout = timeout
