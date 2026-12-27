"""
Media input/output utilities for the Naze API Python SDK.
Supports binary MIME sniffing, multipart/form-data encoding (httpx + stdlib urllib),
and safe JSON base64 / Data URI serialization.
"""

import base64
import os
import re
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

MIME_TO_EXT: Dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/bmp": "bmp",
    "image/svg+xml": "svg",
    "image/x-icon": "ico",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "weba",
    "audio/flac": "flac",
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
    "video/x-matroska": "mkv",
    "application/pdf": "pdf",
    "application/zip": "zip",
    "application/gzip": "gz",
    "application/octet-stream": "bin",
}

EXT_TO_MIME: Dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "svg": "image/svg+xml",
    "ico": "image/x-icon",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "mkv": "video/x-matroska",
    "pdf": "application/pdf",
    "zip": "application/zip",
    "gz": "application/gzip",
}

_DATA_URI_RE = re.compile(r"^data:([^;,]+);base64,(.+)$", re.IGNORECASE | re.DOTALL)


def detect_media_type(data: bytes, filename: Optional[str] = None) -> Tuple[str, str]:
    """Detect (mime_type, extension) from magic bytes with optional filename fallback."""
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if len(data) >= 4 and data[:4] == b"GIF8":
        return "image/gif", "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav", "wav"
    if len(data) >= 2 and data[:2] == b"BM":
        return "image/bmp", "bmp"
    if len(data) >= 4 and data[:4] == b"%PDF":
        return "application/pdf", "pdf"
    if len(data) >= 4 and data[:4] == b"PK\x03\x04":
        return "application/zip", "zip"
    if len(data) >= 4 and data[:4] == b"OggS":
        return "audio/ogg", "ogg"
    if len(data) >= 4 and data[:4] == b"fLaC":
        return "audio/flac", "flac"
    if len(data) >= 8 and data[4:8] == b"ftyp":
        return "video/mp4", "mp4"
    if len(data) >= 4 and data[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm", "webm"
    if len(data) >= 3 and (data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)):
        return "audio/mpeg", "mp3"

    if filename:
        ext = os.path.splitext(filename)[1].lstrip(".").lower()
        if ext in EXT_TO_MIME:
            return EXT_TO_MIME[ext], ext

    return "application/octet-stream", "bin"


def is_json_content_type(content_type: Optional[str]) -> bool:
    if not content_type:
        return False
    mime = content_type.split(";")[0].strip().lower()
    return mime == "application/json" or mime.endswith("+json")


def is_binary_content_type(
    content_type: Optional[str], content_disposition: Optional[str] = None
) -> bool:
    mime = (content_type or "").split(";")[0].strip().lower()
    if is_json_content_type(mime):
        return False
    if (
        mime.startswith("image/")
        or mime.startswith("audio/")
        or mime.startswith("video/")
        or mime.startswith("font/")
        or mime in {
            "application/octet-stream",
            "application/pdf",
            "application/zip",
            "application/gzip",
            "application/x-tar",
        }
    ):
        return True
    if (
        content_disposition
        and re.search(r"\battachment\b", content_disposition, re.IGNORECASE)
        and mime
        and not mime.startswith("text/")
        and mime != "application/xml"
    ):
        return True
    return False


def parse_content_disposition_filename(header: Optional[str]) -> Optional[str]:
    if not header:
        return None
    utf8_match = re.search(r"filename\*\s*=\s*UTF-8''([^;\r\n]+)", header, re.IGNORECASE)
    if utf8_match:
        decoded = urllib.parse.unquote(utf8_match.group(1).strip())
        clean = os.path.basename(decoded.replace("\\", "/")).strip()
        if clean:
            return clean
    basic_match = re.search(r'filename\s*=\s*(?:"([^"]+)"|([^;\r\n]+))', header, re.IGNORECASE)
    if basic_match:
        raw = (basic_match.group(1) or basic_match.group(2) or "").strip()
        clean = os.path.basename(raw.replace("\\", "/")).strip()
        if clean:
            return clean
    return None


def parse_data_uri(value: str) -> Optional[Tuple[str, bytes]]:
    m = _DATA_URI_RE.match(value.strip())
    if not m:
        return None
    try:
        return m.group(1).strip().lower(), base64.b64decode(m.group(2))
    except Exception:
        return None


@dataclass(frozen=True)
class NazeFile:
    """Explicit binary media wrapper for Naze API uploads and media parameters."""

    data: bytes
    filename: str
    content_type: str

    @classmethod
    def from_bytes(
        cls,
        data: Union[bytes, bytearray, memoryview],
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> "NazeFile":
        raw = bytes(data)
        guessed_mime, guessed_ext = detect_media_type(raw, filename)
        mime = content_type or guessed_mime
        ext = MIME_TO_EXT.get(mime.lower(), guessed_ext)
        name = filename or f"upload.{ext}"
        return cls(data=raw, filename=name, content_type=mime)

    @classmethod
    def from_path(
        cls,
        file_path: Union[str, Path],
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> "NazeFile":
        p = Path(file_path)
        raw = p.read_bytes()
        return cls.from_bytes(raw, filename=filename or p.name, content_type=content_type)

    def to_base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    def to_data_uri(self) -> str:
        return f"data:{self.content_type};base64,{self.to_base64()}"


def is_media_object(value: Any) -> bool:
    """Returns True if value is a binary payload or file-like object."""
    return isinstance(value, (NazeFile, bytes, bytearray, memoryview, Path)) or (
        hasattr(value, "read") and callable(value.read)
    )


def _read_bytes_once(obj: Any) -> bytes:
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return bytes(obj)
    if isinstance(obj, Path):
        return obj.read_bytes()
    if hasattr(obj, "read") and callable(obj.read):
        content = obj.read()
        if isinstance(content, str):
            return content.encode("utf-8")
        return bytes(content)
    raise TypeError(f"Unsupported binary file type: {type(obj).__name__}")


def prepare_file_tuple(value: Any, default_name: str = "upload") -> Tuple[str, bytes, str]:
    """
    Normalize any supported file input into a reusable (filename, bytes, content_type) tuple.
    Streams are buffered once so automatic origin failover never retries an exhausted handle.
    """
    if isinstance(value, NazeFile):
        return value.filename, value.data, value.content_type

    if isinstance(value, tuple):
        if len(value) == 2:
            fname, content = value
            raw = _read_bytes_once(content)
            mime, _ = detect_media_type(raw, str(fname))
            return str(fname), raw, mime
        if len(value) >= 3:
            fname, content, mime = value[0], value[1], value[2]
            raw = _read_bytes_once(content)
            if not mime:
                mime, _ = detect_media_type(raw, str(fname))
            return str(fname), raw, str(mime)
        raise ValueError("File tuple must be (filename, content) or (filename, content, content_type)")

    if isinstance(value, Path):
        nf = NazeFile.from_path(value)
        return nf.filename, nf.data, nf.content_type

    if isinstance(value, str):
        parsed = parse_data_uri(value)
        if parsed:
            mime, raw = parsed
            ext = MIME_TO_EXT.get(mime, detect_media_type(raw)[1])
            return f"{default_name}.{ext}", raw, mime
        raise ValueError(
            "String passed as file must be a 'data:<mime>;base64,...' URI. "
            "For local paths, wrap with pathlib.Path(path) or NazeFile.from_path(path)."
        )

    raw = _read_bytes_once(value)
    existing_name = getattr(value, "name", None)
    fname = os.path.basename(existing_name) if isinstance(existing_name, str) and existing_name else None
    mime, ext = detect_media_type(raw, fname)
    return fname or f"{default_name}.{ext}", raw, mime


def prepare_files_dict(files: Any) -> Dict[str, Tuple[str, bytes, str]]:
    """Normalize files argument (single file or mapping of field -> file) for multipart upload."""
    if files is None:
        return {}
    if isinstance(files, dict):
        return {str(field): prepare_file_tuple(val, default_name=str(field)) for field, val in files.items() if val is not None}
    return {"file": prepare_file_tuple(files, default_name="file")}


def encode_multipart_formdata(
    fields: Optional[Dict[str, Any]],
    files: Dict[str, Tuple[str, bytes, str]],
) -> Tuple[bytes, str]:
    """Pure-stdlib RFC 7578 multipart/form-data encoder for urllib fallback."""
    boundary = f"----NazeBoundary{uuid.uuid4().hex}"
    chunks = []
    b_boundary = boundary.encode("ascii")

    if fields:
        for key, value in fields.items():
            if value is None:
                continue
            safe_key = str(key).replace('"', '\\"')
            if isinstance(value, bool):
                val_str = "true" if value else "false"
            else:
                val_str = str(value)
            chunks.append(
                b"--" + b_boundary + b"\r\n"
                + f'Content-Disposition: form-data; name="{safe_key}"\r\n\r\n'.encode("utf-8")
                + val_str.encode("utf-8")
                + b"\r\n"
            )

    for field_name, (filename, content, content_type) in files.items():
        safe_field = str(field_name).replace('"', '\\"')
        safe_fname = os.path.basename(str(filename).replace("\\", "/")).replace('"', '\\"') or "upload.bin"
        safe_ct = re.sub(r"[\r\n]", "", str(content_type or "application/octet-stream"))
        chunks.append(
            b"--" + b_boundary + b"\r\n"
            + f'Content-Disposition: form-data; name="{safe_field}"; filename="{safe_fname}"\r\n'.encode("utf-8")
            + f"Content-Type: {safe_ct}\r\n\r\n".encode("utf-8")
            + content
            + b"\r\n"
        )

    chunks.append(b"--" + b_boundary + b"--\r\n")
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def normalize_json_payload(value: Any, key_name: str = "", depth: int = 0) -> Any:
    """Safely encode binary values inside JSON payloads (raw base64 for `buffer`, Data URI otherwise)."""
    if value is None or depth > 8:
        return value

    if isinstance(value, NazeFile):
        return value.to_base64() if key_name == "buffer" else value.to_data_uri()

    if isinstance(value, (bytes, bytearray, memoryview, Path)) or (hasattr(value, "read") and callable(value.read)):
        nf = NazeFile.from_path(value) if isinstance(value, Path) else NazeFile.from_bytes(_read_bytes_once(value))
        return nf.to_base64() if key_name == "buffer" else nf.to_data_uri()

    if isinstance(value, dict):
        return {k: normalize_json_payload(v, str(k), depth + 1) for k, v in value.items() if v is not None}

    if isinstance(value, list):
        return [normalize_json_payload(item, key_name, depth + 1) for item in value]

    return value
