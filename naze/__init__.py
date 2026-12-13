"""
Naze API Python Client SDK
Official enterprise-grade client for https://naze.dev (1,380+ endpoints across 30 categories).
"""

from .client import Naze, AsyncNaze
from .exceptions import (
    NazeError,
    NazeApiError,
    AuthenticationError,
    RateLimitError,
    NazeConnectionError,
)
from .response import NazeResponse

__version__ = "2.1.1"
__all__ = [
    "Naze",
    "AsyncNaze",
    "NazeResponse",
    "NazeError",
    "NazeApiError",
    "AuthenticationError",
    "RateLimitError",
    "NazeConnectionError",
]
