<div align="center">

# naze-api (Python SDK)

[![PyPI Version](https://img.shields.io/pypi/v/naze-api.svg?style=flat-square)](https://pypi.org/project/naze-api/)
[![Python Versions](https://img.shields.io/pypi/pyversions/naze-api.svg?style=flat-square)](https://pypi.org/project/naze-api/)
[![Typing](https://img.shields.io/badge/Typing-PEP%20561-3776AB.svg?style=flat-square)](https://peps.python.org/pep-0561/)
[![License](https://img.shields.io/github/license/nazedev/naze-api-python.svg?style=flat-square)](https://github.com/nazedev/naze-api-python/blob/main/LICENSE)

**Official Python Client SDK for [Naze API](https://naze.dev).**

Lightweight, strictly typed client with native synchronous (`Naze`) and asynchronous (`AsyncNaze`) support for 1,420+ REST endpoints across 30 categories, with full binary media I/O.

[Documentation](https://naze.dev/docs) · [API Reference](https://naze.dev/docs/api) · [PyPI Package](https://pypi.org/project/naze-api/) · [Issue Tracker](https://github.com/nazedev/naze-api-python/issues)

</div>

---

## Overview

`naze-api` is the official Python SDK for [Naze API](https://naze.dev). Designed for both traditional synchronous applications and high-concurrency `asyncio` workloads (such as FastAPI services, Telegram bots, and Discord bots), the SDK offers dynamic namespace dispatch, dot-accessible response wrappers, and structured exception classes.

### Key Capabilities

| Capability | Description |
| :--- | :--- |
| **Comprehensive Coverage** | Programmatic access to 1,420+ REST endpoints across 30 domain categories plus API key introspection via an auto-generated route registry (including multi-segment routes like `client.ai.aiart_image` and `client.education.nasa_apod_date`). |
| **Full Media Input & Output** | Preserves untouched binary `bytes` (`.content`, `bytes(res)`, `.save()`, `.to_data_uri()`) for image/audio/video responses and supports multipart/JSON uploads from `bytes`, `Path`, `NazeFile`, file streams, tuples, Data URIs, or URLs (both `httpx` and stdlib `urllib`). |
| **Dual Sync & Async Architecture** | Use `Naze` for synchronous scripts or `AsyncNaze` for non-blocking `asyncio` applications. |
| **HTTP/2 & Connection Pooling** | Powered by `httpx` with automatic connection reuse, redirect handling, and configurable timeouts. |
| **Structured Response Wrapper** | Access response fields via `res.result`, `res.data`, `res.request_id`, attribute notation, or dictionary indexing. |
| **Write-Safe Automatic Failover** | Seamlessly fails over from `https://naze.dev/api/v1` to `https://nazedev-api.hf.space` on edge/tunnel outages (`530`, `520–526`, non-JSON `502–504`, connect errors) with 60s sticky cooldown and write-safe timeout handling (never replays timed-out `POST` writes). |
| **Rich Exception Hierarchy** | Catch specific failures (`ValidationError`, `AuthenticationError`, `NotFoundError`, `RateLimitError`, `UpstreamError`, `NazeTimeoutError`, `NazeConnectionError`, `NazeApiError`) with `code`, `target`, `details`, `request_id`, and `upstream_status`. |

---

## Requirements

| Requirement | Minimum Version | Notes |
| :--- | :--- | :--- |
| **Python** | `>= 3.8` | Tested across Python 3.8 through 3.13. |
| **httpx** | `>= 0.24.0` | Installed automatically; required for `AsyncNaze` and pooled synchronous requests. |

---

## Installation

Install the package from PyPI using `pip`:

```bash
pip install naze-api
```

Or using `uv`:

```bash
uv add naze-api
```

Or using Poetry:

```bash
poetry add naze-api
```

---

## Configuration

### Environment Variables

Both `Naze` and `AsyncNaze` automatically read your API key from the `NAZE_API_KEY` environment variable when `api_key` is not explicitly supplied.

```bash
export NAZE_API_KEY="nz_live_your_api_key_here"
```

> [!IMPORTANT]
> Never hardcode production API keys in source files or commit them to version control. Always load credentials from environment variables or a secure secret store.

### Client Parameters

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `api_key` | `Optional[str]` | `os.environ.get("NAZE_API_KEY")` | API key attached via `x-api-key`, `apikey` headers, and query fallback. |
| `base_url` | `str` | `"https://naze.dev/api/v1"` | Base URL for all outgoing API requests. |
| `fallback_base_url` | `Optional[str]` | `"https://nazedev-api.hf.space"` *(auto when using default `naze.dev`)* | Automatic failover origin used when the primary gateway is unreachable (network/timeout error, Cloudflare Tunnel `530`, or non-JSON `502`/`503`/`504`). Pass `None` or `""` to disable. |
| `fallback_cooldown` | `float` | `60.0` | Sticky cooldown window (seconds) to route directly to the fallback origin after a primary outage before probing `naze.dev` again for automatic recovery. |
| `timeout` | `float` | `60.0` | Per-attempt request timeout duration in seconds. |
| `headers` | `Optional[Dict[str, str]]` | `None` | Custom default HTTP headers merged into every request. |

---

## Quick Start

### Synchronous Usage (`Naze`)

Use a context manager (`with`) to guarantee that underlying HTTP connection pools are closed cleanly when finished.

```python
from naze import Naze

with Naze(api_key="YOUR_API_KEY") as client:
    # Verify API key validity and remaining quota
    auth = client.auth.verify()
    print("Quota:", auth.data)

    # Download TikTok video metadata
    video = client.download.tiktok(
        url="https://www.tiktok.com/@user/video/123456789"
    )
    print("Video Data:", video.data)

    # Generate an AI response
    chat = client.ai.chatgpt(message="Explain Python context managers concisely.")
    print("AI Response:", chat.data)

    # Perform a domain WHOIS lookup
    whois = client.tools.whois(domain="naze.dev")
    print("WHOIS:", whois.data)
```

### Asynchronous Usage (`AsyncNaze`)

`AsyncNaze` is designed for high-concurrency `asyncio` frameworks including FastAPI, Starlette, `aiogram`, `telethon`, `pyrogram`, and `discord.py`.

```python
import asyncio
from naze import AsyncNaze


async def main() -> None:
    async with AsyncNaze(api_key="YOUR_API_KEY") as client:
        # Execute concurrent API calls efficiently
        tiktok_task = client.download.tiktok(
            url="https://www.tiktok.com/@user/video/123456789"
        )
        ai_task = client.ai.chatgpt(
            message="Summarize the benefits of asyncio in Python."
        )

        video_res, ai_res = await asyncio.gather(tiktok_task, ai_task)
        print("Download Result:", video_res.data)
        print("AI Result:", ai_res.data)


if __name__ == "__main__":
    asyncio.run(main())
```

> [!TIP]
> Always use `with Naze(...)` or `async with AsyncNaze(...)` in long-running services and bots so underlying `httpx` TCP connections are properly released upon shutdown.

---

## Working with Responses & Media (`NazeResponse` / `NazeFile`)

Every endpoint call returns a `NazeResponse` instance supporting both JSON unwrapping (`res.result`, `res.data`, `res.request_id`) and untouched binary media (`res.is_media`, `res.content`, `res.save()`).

```python
from pathlib import Path
from naze import Naze, NazeFile

with Naze(api_key="YOUR_API_KEY") as client:
    # 1. Structured JSON response
    res = client.tools.whois(domain="naze.dev")
    print(res.status_code, res.success, res.request_id)
    print(res.result)

    # 2. Binary image / audio output
    img = client.create.brat(text="hello python")
    assert img.is_media
    print(img.mime_type, img.size, img.filename)
    img.save("out/brat.png")

    audio = client.tools.tts(text="Halo Naze API", lang="id")
    audio.save("out/voice.mp3")

    # 3. Upload media via Path, bytes, BytesIO, NazeFile, or remote URL
    up1 = client.upload.uguuse(file=Path("out/brat.png"))
    up2 = client.upload.top4top(file=NazeFile.from_bytes(img.content, filename="brat.png"))
    up3 = client.upload.uguuse(url="https://example.com/photo.jpg")
    print(up1.result.url, up2.result.url, up3.result.url)
```

### Direct Low-Level Requests

If you need explicit control over HTTP methods, custom paths, or raw request payloads, use the low-level `.get()`, `.post()`, or `.request()` methods on either the client or any category namespace:

```python
# Explicit GET with query parameters
res = client.search.get("tiktok", query="python", type="video")

# Explicit POST with JSON body
ai_res = client.ai.post("chat", json={"messages": [{"role": "user", "content": "Hello"}]})

# Raw client request with custom per-call headers
raw = client.request("GET", "/auth/verify", headers={"x-api-key": "OVERRIDE_KEY"})
```

---

## Error Handling

All SDK exceptions inherit from `NazeError`, allowing granular handling of authentication, rate-limiting, server, and network failures.

```python
from naze import (
    Naze,
    ValidationError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    UpstreamError,
    NazeApiError,
    NazeTimeoutError,
    NazeConnectionError,
)

with Naze(api_key="YOUR_API_KEY") as client:
    try:
        res = client.download.tiktok(url="https://www.tiktok.com/@user/video/123")
        print(res.result)
    except ValidationError as exc:
        print(f"Invalid input [{exc.code}] target={exc.target}: {exc.message}")
    except AuthenticationError as exc:
        print(f"Authentication failed [{exc.status_code}]: {exc.message}")
    except NotFoundError as exc:
        print(f"Not found: {exc.message}")
    except RateLimitError as exc:
        print(f"Rate limit exceeded. Retry after {exc.retry_after} seconds.")
    except UpstreamError as exc:
        print(f"Upstream error [{exc.upstream_status or exc.status_code}] req={exc.request_id}: {exc.message}")
    except NazeApiError as exc:
        print(f"API error [{exc.status_code}]: {exc.message}")
    except NazeTimeoutError as exc:
        print(f"Timed out after {exc.timeout}s: {exc}")
    except NazeConnectionError as exc:
        print(f"Network error: {exc}")
```

### Exception Hierarchy

| Exception Class | Parent Class | Trigger Condition | Key Attributes |
| :--- | :--- | :--- | :--- |
| `NazeError` | `Exception` | Base class for all SDK exceptions. | — |
| `NazeApiError` | `NazeError` | Server returned non-2xx HTTP status or `{ "success": false }`. | `status_code`, `upstream_status`, `code`, `message`, `target`, `details`, `request_id`, `raw_response` |
| `ValidationError` | `NazeApiError` | HTTP `400 Bad Request` or `422 Unprocessable Entity`. | `code`, `target`, `details`, `request_id` |
| `AuthenticationError` | `NazeApiError` | HTTP `401 Unauthorized` or `403 Forbidden`. | `status_code`, `code`, `message`, `request_id` |
| `NotFoundError` | `NazeApiError` | HTTP `404 Not Found`. | `status_code`, `message`, `request_id` |
| `RateLimitError` | `NazeApiError` | HTTP `429 Too Many Requests`. | `retry_after`, `code`, `message`, `request_id` |
| `UpstreamError` | `NazeApiError` | Upstream `502`/`503`/`504` (including Cloudflare wire `500` + `X-Upstream-Status`). | `status_code`, `upstream_status`, `code`, `request_id` |
| `NazeConnectionError` | `NazeError` | DNS failure, socket error, or connection reset. | `url` |
| `NazeTimeoutError` | `NazeConnectionError` | Request exceeded configured `timeout`. | `timeout`, `url` |

> [!WARNING]
> When catching `RateLimitError`, always inspect `exc.retry_after` (in seconds) before scheduling a retry to avoid repeated throttling.

---

## Category Namespaces

The SDK exposes 31 namespaces (30 feature categories plus Authentication):

| Category | Access Pattern | Scope & Capabilities |
| :--- | :--- | :--- |
| **Authentication** | `client.auth` | API key verification, active scopes, and daily quota introspection. |
| **AI** | `client.ai` | ChatGPT, Gemini, DeepSeek, Claude, Flux image generation, and AI tools. |
| **Animals** | `client.animals` | Animal facts, breed datasets, images, and converters. |
| **Anime** | `client.anime` | Anime search, character profiles, wallpapers, and schedules. |
| **Bypass** | `client.bypass` | Link decoders, URL shortener bypassers, and redirect extractors. |
| **Create** | `client.create` | Image generators, meme makers, filters, and text styling. |
| **Developer** | `client.developer` | DNS lookup, WHOIS, package registry info, and IP intelligence. |
| **Download** | `client.download` | TikTok, YouTube, Instagram, Douyin, Spotify, and Facebook downloaders. |
| **Education** | `client.education` | Astronomy datasets, exoplanets, math solvers, and educational references. |
| **Entertainment** | `client.entertainment` | Trivia, jokes, text transforms, and entertainment datasets. |
| **Ephoto360** | `client.ephoto360` | 3D typography and custom text photo rendering. |
| **Finance** | `client.finance` | Exchange rates, bank code lookups, BIN validation, and market data. |
| **Games** | `client.games` | Game account lookups, player statistics, and leaderboards. |
| **Geography** | `client.geography` | Country metadata, coordinates, and geospatial utilities. |
| **Health** | `client.health` | Medical calculators, BMI, calorie estimators, and health references. |
| **Media** | `client.media` | Subtitle search, streaming helpers, and media metadata. |
| **Music** | `client.music` | Track search, lyrics, audio metadata, and Spotify utilities. |
| **News** | `client.news` | Real-time global and Indonesian news feeds. |
| **Other** | `client.other` | Postal codes, Fear & Greed index, and miscellaneous utilities. |
| **Photofunia** | `client.photofunia` | Billboard, retro, neon, and graffiti image templates. |
| **Primbon** | `client.primbon` | Traditional Indonesian calendar, weton, and cultural references. |
| **Random** | `client.random` | Randomized quotes, avatars, trivia facts, and memes. |
| **Religion** | `client.religion` | Quran verses, Hadith collections, daily prayers, and schedules. |
| **Search** | `client.search` | Web search, DuckDuckGo, Google CSE, TikTok, and YouTube search. |
| **Social** | `client.social` | Social profile inspection, account analytics, and follower metrics. |
| **Sports** | `client.sports` | Sports fixtures, league standings, and tournament tables. |
| **Text** | `client.text` | Morse code, Zalgo, ciphers, encoders, and text utilities. |
| **Textpro** | `client.textpro` | 100+ TextPro 3D neon, metallic, glowing, and glitch banners. |
| **Tools** | `client.tools` | 2FA generators, QR code and barcode tools, encryption, and converters. |
| **Upload** | `client.upload` | Temporary file and image hosting uploaders. |
| **Weather** | `client.weather` | BMKG weather forecasts, earthquake alerts, and air quality indices. |

> [!NOTE]
> Convenience aliases are available on both `Naze` and `AsyncNaze`: `client.authentication` (`client.auth`), `client.downloader` (`client.download`), and `client.uploader` (`client.upload`).

> [!CAUTION]
> Dynamic method dispatch converts Python `snake_case` names to `kebab-case` paths by default (for example, `client.tools.nik_checker()` maps to `/tools/nik-checker`). For endpoints containing nested slashes (such as `/weather/bmkg/earthquake/latest`), invoke them explicitly using `client.weather.get("bmkg/earthquake/latest")`.

---

## Development & Testing

Clone the repository and run the unit test suite locally:

```bash
pip install -e ".[dev]"
pytest
```

---

## Resources

- **Official Website**: [https://naze.dev](https://naze.dev)
- **API Documentation**: [https://naze.dev/docs](https://naze.dev/docs)
- **PyPI Package**: [https://pypi.org/project/naze-api/](https://pypi.org/project/naze-api/)
- **JavaScript / TypeScript SDK**: [https://www.npmjs.com/package/naze-api](https://www.npmjs.com/package/naze-api)

---

## License

Released under the **ISC License**. Copyright (c) 2026 [nazedev](https://naze.dev).
