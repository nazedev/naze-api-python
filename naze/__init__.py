"""
Naze API Python Client SDK
Official enterprise-grade client for https://naze.dev (1,380+ endpoints across 30 categories).
"""

from .client import (
    Naze,
    AsyncNaze,
    DEFAULT_BASE_URL,
    DEFAULT_FALLBACK_BASE_URL,
    DEFAULT_FALLBACK_COOLDOWN,
)
from .exceptions import (
    NazeError,
    NazeApiError,
    AuthenticationError,
    RateLimitError,
    NazeConnectionError,
)
from .response import NazeResponse

__version__ = "2.2.0"
__all__ = [
    "Naze",
    "AsyncNaze",
    "DEFAULT_BASE_URL",
    "DEFAULT_FALLBACK_BASE_URL",
    "DEFAULT_FALLBACK_COOLDOWN",
    "NazeResponse",
    "NazeError",
    "NazeApiError",
    "AuthenticationError",
    "RateLimitError",
    "NazeConnectionError",
]
