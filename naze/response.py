"""
Response wrapper for Naze API responses (JSON, Binary Media, and Plain Text).
"""

import base64
import json as _json
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Union

from .media import MIME_TO_EXT, detect_media_type, parse_content_disposition_filename


class NazeResponse:
    """
    Structured response wrapper supporting JSON attribute/dict access AND untouched binary media output.

    JSON example:
        res = client.download.tiktok(url="...")
        print(res.success)       # True
        print(res.result)        # Unwrapped result payload
        print(res.data)          # Alias for data/result
        print(res.request_id)    # Server trace ID
        print(res.json())        # Raw dict

    Media example:
        img = client.create.brat(text="hello")
        assert img.is_media
        print(img.content_type, img.size)
        img.save("brat.png")
        raw_bytes = bytes(img)
    """

    def __init__(
        self,
        data: Any,
        status_code: int = 200,
        headers: Optional[Dict[str, str]] = None,
        *,
        content: Optional[bytes] = None,
        content_type: Optional[str] = None,
        filename: Optional[str] = None,
        is_media: bool = False,
    ):
        self._raw_data = data
        self._content_bytes = content
        self._is_media = bool(is_media)
        self.status_code = status_code
        self.headers = headers or {}

        ct_header = content_type or self._get_header("content-type") or ""
        self._content_type = ct_header
        mime = ct_header.split(";")[0].strip().lower()
        if self._is_media and self._content_bytes is not None:
            guessed_mime, guessed_ext = detect_media_type(self._content_bytes)
            if not mime or mime == "application/octet-stream":
                mime = guessed_mime
                if not self._content_type:
                    self._content_type = mime
            self._mime_type = mime
            self._extension = MIME_TO_EXT.get(mime, guessed_ext)
            self._filename = (
                filename
                or parse_content_disposition_filename(self._get_header("content-disposition"))
                or f"media.{self._extension}"
            )
        else:
            self._mime_type = mime or "application/json"
            self._extension = MIME_TO_EXT.get(self._mime_type)
            self._filename = filename or parse_content_disposition_filename(
                self._get_header("content-disposition")
            )

    def _get_header(self, name: str) -> Optional[str]:
        target = name.lower()
        for k, v in self.headers.items():
            if str(k).lower() == target and v is not None:
                return str(v)
        return None

    @property
    def is_media(self) -> bool:
        return self._is_media

    @property
    def is_json(self) -> bool:
        return not self._is_media and isinstance(self._raw_data, (dict, list))

    @property
    def content_type(self) -> str:
        return self._content_type or self._mime_type

    @property
    def mime_type(self) -> str:
        return self._mime_type

    @property
    def filename(self) -> Optional[str]:
        return self._filename

    @property
    def extension(self) -> Optional[str]:
        return self._extension

    @property
    def content(self) -> bytes:
        """Raw response bytes (untouched binary bytes for media, UTF-8 bytes for JSON/text)."""
        if self._content_bytes is not None:
            return self._content_bytes
        if isinstance(self._raw_data, bytes):
            return self._raw_data
        if isinstance(self._raw_data, str):
            return self._raw_data.encode("utf-8")
        return _json.dumps(self._raw_data, ensure_ascii=False).encode("utf-8")

    @property
    def text(self) -> str:
        """Text representation (raises ValueError if binary media)."""
        if self._is_media:
            raise ValueError("Cannot decode binary media response as text. Use .content, .save(), or .to_base64().")
        if isinstance(self._raw_data, str):
            return self._raw_data
        if self._content_bytes is not None:
            return self._content_bytes.decode("utf-8", errors="replace")
        return _json.dumps(self._raw_data, ensure_ascii=False)

    @property
    def size(self) -> int:
        return len(self.content)

    @property
    def success(self) -> bool:
        if isinstance(self._raw_data, dict):
            return bool(self._raw_data.get("success", self.status_code < 400))
        return self.status_code < 400

    @property
    def code(self) -> int:
        if isinstance(self._raw_data, dict) and isinstance(self._raw_data.get("code"), int):
            return self._raw_data["code"]
        return self.status_code

    @property
    def result(self) -> Any:
        """Unwraps `result` (or `data`) for standard Naze API JSON responses, or returns raw bytes for media."""
        if self._is_media:
            return self.content
        if isinstance(self._raw_data, dict):
            if "result" in self._raw_data:
                val = self._raw_data["result"]
            elif "data" in self._raw_data:
                val = self._raw_data["data"]
            else:
                val = self._raw_data
            if isinstance(val, dict):
                return NazeResponse(val, self.status_code, self.headers)
            return val
        return self._raw_data

    @property
    def data(self) -> Any:
        """Unwraps `data` (then `result`) for compatibility across v2.x and enterprise response formats."""
        if self._is_media:
            return self.content
        if isinstance(self._raw_data, dict):
            if "data" in self._raw_data:
                val = self._raw_data["data"]
            elif "result" in self._raw_data:
                val = self._raw_data["result"]
            else:
                val = self._raw_data
            if isinstance(val, dict):
                return NazeResponse(val, self.status_code, self.headers)
            return val
        return self._raw_data

    @property
    def message(self) -> Optional[str]:
        if isinstance(self._raw_data, dict):
            msg = self._raw_data.get("message")
            return str(msg) if msg is not None else None
        return None

    @property
    def meta(self) -> Optional[Dict[str, Any]]:
        if isinstance(self._raw_data, dict) and isinstance(self._raw_data.get("meta"), dict):
            return self._raw_data["meta"]
        return None

    @property
    def request_id(self) -> Optional[str]:
        m = self.meta
        if m and isinstance(m.get("requestId"), str):
            return m["requestId"]
        return None

    @property
    def execution_time(self) -> Optional[str]:
        m = self.meta
        if m and isinstance(m.get("executionTime"), str):
            return m["executionTime"]
        return None

    def save(self, file_path: Union[str, Path]) -> Path:
        """Write raw response bytes to disk, creating parent directories if needed."""
        target = Path(file_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.content)
        return target

    def to_base64(self) -> str:
        """Encode raw response bytes as a base64 ASCII string."""
        return base64.b64encode(self.content).decode("ascii")

    def to_data_uri(self) -> str:
        """Encode raw response bytes as a Data URI (`data:<mime>;base64,...`)."""
        return f"data:{self._mime_type};base64,{self.to_base64()}"

    def json(self) -> Any:
        """Returns the raw parsed JSON structure (dict or list). Raises ValueError for binary media."""
        if self._is_media:
            raise ValueError(
                f"Response is binary media ({self._mime_type}, {self.size} bytes), not JSON. "
                "Use .content, .save(), or .to_base64()."
            )
        return self._raw_data

    def to_dict(self) -> Dict[str, Any]:
        if isinstance(self._raw_data, dict):
            return self._raw_data
        if self._is_media:
            return {
                "is_media": True,
                "content_type": self.content_type,
                "filename": self.filename,
                "size": self.size,
                "status_code": self.status_code,
            }
        return {"data": self._raw_data}

    def __bytes__(self) -> bytes:
        return self.content

    def __getitem__(self, key: str) -> Any:
        if isinstance(self._raw_data, dict):
            return self._raw_data[key]
        raise TypeError(f"Response is {type(self._raw_data).__name__}, not a dictionary.")

    def __contains__(self, key: str) -> bool:
        if isinstance(self._raw_data, dict):
            return key in self._raw_data
        return False

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(f"'NazeResponse' object has no attribute '{name}'")
        if isinstance(self._raw_data, dict) and name in self._raw_data:
            val = self._raw_data[name]
            if isinstance(val, dict):
                return NazeResponse(val, self.status_code, self.headers)
            return val
        raise AttributeError(f"'NazeResponse' object has no attribute '{name}'")

    def __repr__(self) -> str:
        if self._is_media:
            return f"<NazeResponse [{self.status_code}] media={self._mime_type} size={self.size}B filename={self._filename!r}>"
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
