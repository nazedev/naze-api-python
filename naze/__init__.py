"""
Naze API Python Client SDK
Official enterprise-grade client for https://naze.dev (1,420+ endpoints across 30 categories).
"""

from .client import (
    AsyncNaze,
    DEFAULT_BASE_URL,
    DEFAULT_FALLBACK_BASE_URL,
    DEFAULT_FALLBACK_COOLDOWN,
    DEFAULT_TIMEOUT,
    Naze,
)
from .exceptions import (
    AuthenticationError,
    NazeApiError,
    NazeConnectionError,
    NazeError,
    NazeTimeoutError,
    NotFoundError,
    RateLimitError,
    UpstreamError,
    ValidationError,
)
from .media import NazeFile, detect_media_type
from .response import NazeResponse

__version__ = "2.3.0"
__all__ = [
    "Naze",
    "AsyncNaze",
    "NazeFile",
    "detect_media_type",
    "DEFAULT_BASE_URL",
    "DEFAULT_FALLBACK_BASE_URL",
    "DEFAULT_FALLBACK_COOLDOWN",
    "DEFAULT_TIMEOUT",
    "NazeResponse",
    "NazeError",
    "NazeApiError",
    "ValidationError",
    "AuthenticationError",
    "NotFoundError",
    "RateLimitError",
    "UpstreamError",
    "NazeConnectionError",
    "NazeTimeoutError",
]
