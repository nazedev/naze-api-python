"""
Exception classes for the Naze API Python SDK.
"""

from typing import Optional, Any


class NazeError(Exception):
    """Base exception for all Naze SDK errors."""
    pass


class NazeApiError(NazeError):
    """
    Raised when Naze API returns a non-2xx status code.
    
    Attributes:
        status_code (int): HTTP status code returned by the server.
        message (str): Human-readable error message.
        code (str, optional): Internal error code.
        raw_response (Any, optional): Raw deserialized response body.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        code: Optional[str] = None,
        raw_response: Optional[Any] = None,
    ):
        super().__init__(f"[{status_code}] {message}")
        self.status_code = status_code
        self.message = message
        self.code = code
        self.raw_response = raw_response


class AuthenticationError(NazeApiError):
    """Raised when authentication fails (HTTP 401 or HTTP 403)."""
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
    ):
        super().__init__(message, status_code, code, raw_response)
        self.retry_after = retry_after


class NazeConnectionError(NazeError):
    """Raised when network, connection, or timeout issues occur."""
    pass
