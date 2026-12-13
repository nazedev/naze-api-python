"""
Response wrapper for Naze API responses.
"""

from typing import Any, Dict, Optional, Iterator


class NazeResponse:
    """
    Structured response wrapper supporting both attribute access and dictionary access.
    
    Example:
        res = client.download.tiktok(url="...")
        print(res.success)      # Attribute access
        print(res["data"])      # Dictionary access
        print(res.json())       # Full dict
    """

    def __init__(self, data: Any, status_code: int = 200, headers: Optional[Dict[str, str]] = None):
        self._raw_data = data
        self.status_code = status_code
        self.headers = headers or {}

    @property
    def success(self) -> bool:
        if isinstance(self._raw_data, dict):
            return self._raw_data.get("success", self.status_code < 400)
        return self.status_code < 400

    @property
    def data(self) -> Any:
        if isinstance(self._raw_data, dict):
            val = self._raw_data.get("data", self._raw_data)
            if isinstance(val, dict):
                return NazeResponse(val, self.status_code, self.headers)
            return val
        return self._raw_data

    @property
    def message(self) -> Optional[str]:
        if isinstance(self._raw_data, dict):
            return self._raw_data.get("message")
        return None

    def json(self) -> Any:
        """Returns the raw parsed JSON structure (dict or list)."""
        return self._raw_data

    def __getitem__(self, key: str) -> Any:
        if isinstance(self._raw_data, dict):
            return self._raw_data[key]
        raise TypeError(f"Response is {type(self._raw_data).__name__}, not a dictionary.")

    def __contains__(self, key: str) -> bool:
        if isinstance(self._raw_data, dict):
            return key in self._raw_data
        return False

    def __getattr__(self, name: str) -> Any:
        if isinstance(self._raw_data, dict) and name in self._raw_data:
            val = self._raw_data[name]
            if isinstance(val, dict):
                return NazeResponse(val, self.status_code, self.headers)
            return val
        raise AttributeError(f"'NazeResponse' object has no attribute '{name}'")

    def __repr__(self) -> str:
        preview = repr(self._raw_data)
        if len(preview) > 100:
            preview = preview[:97] + "..."
        return f"<NazeResponse [{self.status_code}]: {preview}>"

    def __iter__(self) -> Iterator[Any]:
        if isinstance(self._raw_data, dict):
            return iter(self._raw_data)
        elif isinstance(self._raw_data, list):
            return iter(self._raw_data)
        raise TypeError(f"Response is {type(self._raw_data).__name__}, not iterable.")
