"""
Unit and integration tests for the Naze API Python SDK (v2.3.0).
Covers sync (httpx + urllib), async (AsyncNaze), binary media output, multipart/JSON media input,
structured enterprise error handling, route registry dispatch, and write-safe origin failover.
"""

import asyncio
import copy
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from naze import (
    AsyncNaze,
    AuthenticationError,
    DEFAULT_BASE_URL,
    DEFAULT_FALLBACK_BASE_URL,
    DEFAULT_TIMEOUT,
    Naze,
    NazeApiError,
    NazeConnectionError,
    NazeFile,
    NazeResponse,
    NazeTimeoutError,
    NotFoundError,
    RateLimitError,
    UpstreamError,
    ValidationError,
    detect_media_type,
)
from naze.media import encode_multipart_formdata
from naze.services import _resolve_dispatch, _to_endpoint_name

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x10"
    b"\x08\x02\x00\x00\x00\x90\x91h6\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00"
    b"\x04\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
MP3_BYTES = b"ID3\x03\x00\x00\x00\x00\x00\x01\xff\xfb\x90\x00"


def _make_httpx_response(
    status_code: int,
    body=b"",
    content_type: str = "application/json",
    extra_headers=None,
):
    resp = MagicMock()
    resp.status_code = status_code
    if isinstance(body, bytes):
        resp.content = body
        resp.text = body.decode("utf-8", errors="replace")
    else:
        resp.text = str(body)
        resp.content = resp.text.encode("utf-8")
    headers = {"content-type": content_type}
    if extra_headers:
        headers.update(extra_headers)
    resp.headers = headers
    return resp


class TestNazeSDK(unittest.TestCase):

    def test_endpoint_name_mapping_and_route_registry(self):
        self.assertEqual(_to_endpoint_name("arti_mimpi"), "arti-mimpi")
        self.assertEqual(_to_endpoint_name("hari_baik"), "hari-baik")
        self.assertEqual(_to_endpoint_name("nik_checker"), "nik-checker")
        self.assertEqual(_to_endpoint_name("qr_code"), "qrcode")
        self.assertEqual(_to_endpoint_name("clean_url"), "cleanurl")
        self.assertEqual(_to_endpoint_name("check_ml"), "check/ml")
        self.assertEqual(_to_endpoint_name("custom_endpoint"), "custom-endpoint")

        # Multi-segment routes resolved accurately from generated ROUTE_REGISTRY
        p1, m1, _, _, _ = _resolve_dispatch("ai", "aiart_image", {"prompt": "cat"})
        self.assertEqual(p1, "/ai/aiart/image")
        self.assertEqual(m1, "POST")

        p2, m2, _, _, _ = _resolve_dispatch("download", "douyin_download", {"url": "https://v.douyin.com/iJcQ2/"})
        self.assertEqual(p2, "/download/douyin/download")
        self.assertEqual(m2, "GET")

        p3, m3, _, _, _ = _resolve_dispatch("education", "nasa_apod_date", {"date": "2024-01-01"})
        self.assertEqual(p3, "/education/nasa/apod/date")
        self.assertEqual(m3, "GET")

    def test_client_init_and_failover_defaults(self):
        with Naze(api_key="nz_test_key_123") as client:
            self.assertEqual(client.api_key, "nz_test_key_123")
            self.assertEqual(client.base_url, DEFAULT_BASE_URL)
            self.assertEqual(client.fallback_base_url, DEFAULT_FALLBACK_BASE_URL)
            self.assertEqual(client.timeout, DEFAULT_TIMEOUT)
            self.assertEqual(client.default_headers["x-api-key"], "nz_test_key_123")
            self.assertEqual(client.default_headers["apikey"], "nz_test_key_123")

            categories = [
                "ai", "animals", "anime", "bypass", "create", "developer",
                "download", "education", "entertainment", "ephoto360", "finance",
                "games", "geography", "health", "media", "music", "news",
                "other", "photofunia", "primbon", "random", "religion", "search",
                "social", "sports", "text", "textpro", "tools", "upload", "weather",
            ]
            for cat in categories:
                self.assertTrue(hasattr(client, cat), f"Missing service: {cat}")

            self.assertEqual(client.downloader, client.download)
            self.assertEqual(client.uploader, client.upload)
            self.assertTrue(hasattr(client, "auth"))

        with Naze(fallback_base_url=None) as disabled_none:
            self.assertIsNone(disabled_none.fallback_base_url)
        with Naze(fallback_base_url="") as disabled_empty:
            self.assertIsNone(disabled_empty.fallback_base_url)

        with Naze(base_url="http://localhost:7860/") as local_client:
            self.assertEqual(local_client.base_url, "http://localhost:7860")
            self.assertIsNone(local_client.fallback_base_url)

        with Naze(
            base_url="http://localhost:7860/",
            fallback_base_url="https://backup.example.com/",
        ) as custom_fb:
            self.assertEqual(custom_fb.fallback_base_url, "https://backup.example.com")

    def test_response_wrapper_json_result_data_and_dunder_safety(self):
        # Legacy `data` envelope
        payload_data = {
            "success": True,
            "message": "Operation successful",
            "data": {"title": "Sample Title", "count": 42},
        }
        res_d = NazeResponse(payload_data, status_code=200)
        self.assertTrue(res_d.success)
        self.assertEqual(res_d.message, "Operation successful")
        self.assertEqual(res_d.data.title, "Sample Title")
        self.assertEqual(res_d.result.count, 42)
        self.assertEqual(res_d["data"]["count"], 42)
        self.assertIn("message", res_d)
        self.assertEqual(res_d.json(), payload_data)

        # Enterprise `result` + `meta` envelope (actual Naze API backend format)
        payload_res = {
            "success": True,
            "code": 200,
            "result": {"aweme_id": "7685649006264962324", "region": "ID"},
            "meta": {"requestId": "req_abc123", "executionTime": "42ms"},
        }
        res_r = NazeResponse(payload_res, status_code=200)
        self.assertEqual(res_r.code, 200)
        self.assertEqual(res_r.result.aweme_id, "7685649006264962324")
        self.assertEqual(res_r.data.region, "ID")
        self.assertEqual(res_r.request_id, "req_abc123")
        self.assertEqual(res_r.execution_time, "42ms")

        # Dunder safety: copy.copy / private attr lookup must not loop
        copied = copy.copy(res_r)
        self.assertEqual(copied.request_id, "req_abc123")
        self.assertFalse(hasattr(res_r, "_nonexistent_private"))

    def test_binary_media_output_httpx_and_urllib(self):
        # 1. httpx PNG image output
        with Naze(api_key="nz_live_media", fallback_base_url=None) as client:
            client._httpx_client.request = MagicMock(
                return_value=_make_httpx_response(
                    200,
                    PNG_BYTES,
                    "image/png",
                    {"content-disposition": 'inline; filename="brat.png"'},
                )
            )
            img = client.create.brat(text="halo")
            self.assertTrue(img.is_media)
            self.assertFalse(img.is_json)
            self.assertEqual(img.content, PNG_BYTES)
            self.assertEqual(bytes(img), PNG_BYTES)
            self.assertEqual(img.mime_type, "image/png")
            self.assertEqual(img.extension, "png")
            self.assertEqual(img.filename, "brat.png")
            self.assertEqual(img.size, len(PNG_BYTES))
            self.assertTrue(img.to_data_uri().startswith("data:image/png;base64,"))
            with self.assertRaises(ValueError):
                img.json()
            with self.assertRaises(ValueError):
                _ = img.text

            with tempfile.TemporaryDirectory() as tmpdir:
                out_path = img.save(Path(tmpdir) / "nested" / "brat.png")
                self.assertEqual(out_path.read_bytes(), PNG_BYTES)

        # 2. urllib MP3 audio output (preserves exact bytes without UTF-8 corruption)
        class FakeBinaryUrllibResponse:
            def getcode(self): return 200
            def read(self): return MP3_BYTES
            def info(self): return {"Content-Type": "audio/mpeg"}
            def __enter__(self): return self
            def __exit__(self, *args): return False

        with Naze(api_key="nz_live_media", fallback_base_url=None) as client:
            client._httpx_client = None
            with patch("urllib.request.urlopen", return_value=FakeBinaryUrllibResponse()):
                audio = client.tools.tts(text="halo")
                self.assertTrue(audio.is_media)
                self.assertEqual(audio.content, MP3_BYTES)
                self.assertEqual(audio.mime_type, "audio/mpeg")
                self.assertEqual(audio.extension, "mp3")

    def test_media_upload_inputs_multipart_and_json(self):
        self.assertEqual(detect_media_type(PNG_BYTES), ("image/png", "png"))
        self.assertEqual(detect_media_type(MP3_BYTES), ("audio/mpeg", "mp3"))

        # Pure-stdlib multipart encoder check
        body, ct = encode_multipart_formdata({"scale": 2, "raw": True}, {"file": ("pic.png", PNG_BYTES, "image/png")})
        self.assertTrue(ct.startswith("multipart/form-data; boundary="))
        self.assertIn(b'filename="pic.png"', body)
        self.assertIn(PNG_BYTES, body)
        self.assertIn(b"true", body)

        # httpx upload via bytes, Path, BytesIO, URL -> ALL use POST!
        captured = []

        def capture_req(**kwargs):
            captured.append(kwargs)
            return _make_httpx_response(
                200,
                json.dumps({"success": True, "code": 200, "result": {"service": "uguuse", "url": "https://a.uguu.se/x.png"}}),
            )

        with Naze(api_key="nz_live_up", fallback_base_url=None) as client:
            client._httpx_client.request = MagicMock(side_effect=capture_req)

            # A. Upload raw bytes
            r1 = client.upload.uguuse(file=PNG_BYTES)
            self.assertTrue(r1.success)
            self.assertEqual(captured[0]["method"], "POST")
            self.assertEqual(captured[0]["url"], f"{DEFAULT_BASE_URL}/upload/uguuse")
            self.assertEqual(captured[0]["files"]["file"][1], PNG_BYTES)
            self.assertEqual(captured[0]["files"]["file"][2], "image/png")

            # B. Upload remote URL MUST still be POST (fixes v2.2.0 GET 404 bug!)
            client.upload.top4top(url="https://example.com/a.jpg")
            self.assertEqual(captured[1]["method"], "POST")
            self.assertEqual(captured[1]["url"], f"{DEFAULT_BASE_URL}/upload/top4top")
            self.assertEqual(captured[1]["json"], {"url": "https://example.com/a.jpg"})

            # C. Upload via BytesIO + Path + NazeFile
            client.upload.file("uguuse", io.BytesIO(PNG_BYTES))
            self.assertEqual(captured[2]["files"]["file"][1], PNG_BYTES)

            with tempfile.TemporaryDirectory() as tmpdir:
                p = Path(tmpdir) / "sample.png"
                p.write_bytes(PNG_BYTES)
                client.upload.uguuse(file=p)
                self.assertEqual(captured[3]["files"]["file"][0], "sample.png")
                self.assertEqual(captured[3]["files"]["file"][1], PNG_BYTES)

            # D. JSON POST endpoint auto-converts bytes/NazeFile (buffer -> base64, image -> data URI)
            client.post("/create/upscale-imglarger", json={"image": NazeFile.from_bytes(PNG_BYTES), "buffer": PNG_BYTES, "scale": 2})
            self.assertTrue(captured[4]["json"]["image"].startswith("data:image/png;base64,"))
            self.assertFalse(captured[4]["json"]["buffer"].startswith("data:"))

    def test_boolean_query_param_serialization(self):
        captured = []

        def capture_req(**kwargs):
            captured.append(kwargs)
            return _make_httpx_response(200, '{"success": true, "result": {}}')

        with Naze(api_key="nz_live_bool", fallback_base_url=None) as client:
            client._httpx_client.request = MagicMock(side_effect=capture_req)
            client.get("/download/youtube", params={"url": "https://youtu.be/dQw4w9WgXcQ", "raw": True, "faststart": False, "quality": 720})
            self.assertEqual(captured[0]["params"]["raw"], "true")
            self.assertEqual(captured[0]["params"]["faststart"], "false")
            self.assertEqual(captured[0]["params"]["quality"], "720")

    def test_error_handling_hierarchy_and_x_upstream_status(self):
        with Naze() as client:
            # 400 -> ValidationError with target, details, request_id
            with self.assertRaises(ValidationError) as ctx400:
                client._handle_response(
                    400,
                    json.dumps({
                        "success": False,
                        "code": 400,
                        "message": "Parameter 'url' is required",
                        "error": {
                            "code": "MISSING_REQUIRED_PARAMETER",
                            "target": "url",
                            "details": [{"field": "url", "issue": "REQUIRED"}],
                        },
                        "meta": {"requestId": "req_400id"},
                    }),
                    {},
                )
            self.assertEqual(ctx400.exception.status_code, 400)
            self.assertEqual(ctx400.exception.code, "MISSING_REQUIRED_PARAMETER")
            self.assertEqual(ctx400.exception.target, "url")
            self.assertEqual(ctx400.exception.request_id, "req_400id")
            self.assertIn("MISSING_REQUIRED_PARAMETER", str(ctx400.exception))

            # 401 -> AuthenticationError
            with self.assertRaises(AuthenticationError):
                client._handle_response(401, '{"message": "Unauthorized"}', {})

            # 404 -> NotFoundError
            with self.assertRaises(NotFoundError):
                client._handle_response(404, '{"message": "Content not found"}', {})

            # 429 -> RateLimitError
            with self.assertRaises(RateLimitError) as ctx429:
                client._handle_response(429, '{"message": "Rate limit exceeded"}', {"Retry-After": "60"})
            self.assertEqual(ctx429.exception.retry_after, 60)

            # Wire 500 + X-Upstream-Status: 502 (Cloudflare JSON error guard) -> UpstreamError
            with self.assertRaises(UpstreamError) as ctx502:
                client._handle_response(
                    500,
                    json.dumps({
                        "success": False,
                        "code": 502,
                        "message": "Invalid or unavailable upstream response",
                        "error": {"code": "UPSTREAM_ERROR", "target": None, "details": []},
                        "meta": {"requestId": "req_up502"},
                    }),
                    {"X-Upstream-Status": "502"},
                )
            self.assertEqual(ctx502.exception.status_code, 500)
            self.assertEqual(ctx502.exception.upstream_status, 502)
            self.assertEqual(ctx502.exception.code, "UPSTREAM_ERROR")
            self.assertEqual(ctx502.exception.request_id, "req_up502")
            self.assertIsInstance(ctx502.exception, NazeApiError)

            # Plain 500 -> NazeApiError
            with self.assertRaises(NazeApiError):
                client._handle_response(500, '{"message": "Internal Server Error"}', {})

            # Defensive HTTP 200 with success=False -> raises NazeApiError
            with self.assertRaises(NazeApiError):
                client._handle_response(200, '{"success": false, "message": "Soft failure"}', {})

    def test_sync_httpx_failover_on_cf_530_sticky_cooldown_and_recovery(self):
        called_urls = []

        def fake_request(method, url, **kwargs):
            called_urls.append(url)
            if url.startswith(DEFAULT_BASE_URL) and len(called_urls) == 1:
                return _make_httpx_response(530, "<html>Error 1033 Argo Tunnel error</html>", "text/html")
            return _make_httpx_response(200, '{"success": true, "data": {"ok": true}}', "application/json")

        with Naze(api_key="nz_live_test", fallback_cooldown=60.0) as client:
            client._httpx_client.request = MagicMock(side_effect=fake_request)

            res1 = client.download.tiktok(url="https://vt.tiktok.com/abc")
            self.assertTrue(res1.success)
            self.assertEqual(called_urls, [
                "https://naze.dev/api/v1/download/tiktok",
                "https://nazedev-api.hf.space/download/tiktok",
            ])

            res2 = client.download.tiktok(url="https://vt.tiktok.com/def")
            self.assertTrue(res2.success)
            self.assertEqual(len(called_urls), 3)
            self.assertEqual(called_urls[2], "https://nazedev-api.hf.space/download/tiktok")

            client._primary_unhealthy_until = 0.0
            res3 = client.download.tiktok(url="https://vt.tiktok.com/ghi")
            self.assertTrue(res3.success)
            self.assertEqual(len(called_urls), 4)
            self.assertEqual(called_urls[3], "https://naze.dev/api/v1/download/tiktok")

    def test_sync_failover_rules_html_vs_json_and_write_safety(self):
        # A. Network error -> fails over to HF Space
        with Naze(api_key="nz_live_test", fallback_cooldown=0) as client:
            calls = []

            def net_fail_then_ok(method, url, **kwargs):
                calls.append(url)
                if url.startswith(DEFAULT_BASE_URL):
                    raise httpx.ConnectError("Connection refused")
                return _make_httpx_response(200, '{"success": true, "data": "from_hf"}')

            client._httpx_client.request = MagicMock(side_effect=net_fail_then_ok)
            res = client.tools.whois(domain="naze.dev")
            self.assertEqual(res.data, "from_hf")
            self.assertEqual(len(calls), 2)

        # B. HTML 502 Bad Gateway -> fails over to HF Space
        with Naze(api_key="nz_live_test", fallback_cooldown=0) as client:
            calls = []

            def html_502_then_ok(method, url, **kwargs):
                calls.append(url)
                if url.startswith(DEFAULT_BASE_URL):
                    return _make_httpx_response(502, "<html>502 Bad Gateway</html>", "text/html; charset=UTF-8")
                return _make_httpx_response(200, '{"success": true, "data": "hf_ok"}')

            client._httpx_client.request = MagicMock(side_effect=html_502_then_ok)
            res = client.tools.whois(domain="naze.dev")
            self.assertEqual(res.data, "hf_ok")
            self.assertEqual(len(calls), 2)

        # C. JSON 502 from backend endpoint -> MUST NOT failover
        with Naze(api_key="nz_live_test", fallback_cooldown=0) as client:
            calls = []

            def json_502(method, url, **kwargs):
                calls.append(url)
                return _make_httpx_response(
                    502,
                    '{"success": false, "code": 502, "message": "Upstream scraper failed"}',
                    "application/json; charset=utf-8",
                )

            client._httpx_client.request = MagicMock(side_effect=json_502)
            with self.assertRaises(UpstreamError) as ctx:
                client.download.savetube(url="https://youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertEqual(ctx.exception.status_code, 502)
            self.assertEqual(len(calls), 1)

        # D. Write-safety: POST ReadTimeout MUST NOT replay to fallback origin
        with Naze(api_key="nz_live_test", fallback_cooldown=0) as client:
            calls = []

            def post_read_timeout(method, url, **kwargs):
                calls.append(url)
                raise httpx.ReadTimeout("Read timed out after body sent")

            client._httpx_client.request = MagicMock(side_effect=post_read_timeout)
            with self.assertRaises(NazeTimeoutError):
                client.upload.uguuse(file=PNG_BYTES)
            self.assertEqual(len(calls), 1, "POST must not replay on ReadTimeout")

        # E. POST with BytesIO DOES failover safely on ConnectError (stream buffered once, never 0 bytes!)
        with Naze(api_key="nz_live_test", fallback_cooldown=0) as client:
            payloads = []

            def connect_err_then_ok(method, url, **kwargs):
                payloads.append((url, kwargs["files"]["file"][1]))
                if url.startswith(DEFAULT_BASE_URL):
                    raise httpx.ConnectError("STB offline")
                return _make_httpx_response(200, '{"success": true, "result": {"url": "https://a.uguu.se/ok.png"}}')

            client._httpx_client.request = MagicMock(side_effect=connect_err_then_ok)
            r = client.upload.uguuse(file=io.BytesIO(PNG_BYTES))
            self.assertTrue(r.success)
            self.assertEqual(len(payloads), 2)
            self.assertEqual(payloads[0][1], PNG_BYTES)
            self.assertEqual(payloads[1][1], PNG_BYTES)

        # F. 401 -> MUST NOT failover
        with Naze(api_key="nz_live_bad", fallback_cooldown=0) as client:
            calls = []

            def auth_401(method, url, **kwargs):
                calls.append(url)
                return _make_httpx_response(401, '{"message": "Invalid API Key"}')

            client._httpx_client.request = MagicMock(side_effect=auth_401)
            with self.assertRaises(AuthenticationError):
                client.auth.verify()
            self.assertEqual(len(calls), 1)

    def test_sync_urllib_failover_without_httpx(self):
        seen_urls = []

        class FakeUrllibResponse:
            def __init__(self, code, body):
                self._code = code
                self._body = body.encode("utf-8")

            def getcode(self): return self._code
            def read(self): return self._body
            def info(self): return {"Content-Type": "application/json"}
            def __enter__(self): return self
            def __exit__(self, *args): return False

        def fake_urlopen(req, timeout=None):
            seen_urls.append(req.full_url)
            if req.full_url.startswith(DEFAULT_BASE_URL):
                raise urllib.error.URLError("Name or service not known")
            return FakeUrllibResponse(200, '{"success": true, "data": "urllib_hf_ok"}')

        with Naze(api_key="nz_live_test") as client:
            client._httpx_client = None
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                res = client.tools.whois(domain="naze.dev")
                self.assertEqual(res.data, "urllib_hf_ok")
                self.assertEqual(len(seen_urls), 2)
                self.assertTrue(seen_urls[0].startswith("https://naze.dev/api/v1/tools/whois"))
                self.assertTrue(seen_urls[1].startswith("https://nazedev-api.hf.space/tools/whois"))

    def test_async_naze_failover_media_io_and_write_safety(self):
        async def run_async_checks():
            called_urls = []

            async def fake_async_request(method, url, **kwargs):
                called_urls.append((method, url))
                if len(called_urls) == 1:
                    return _make_httpx_response(530, "<html>Cloudflare 530</html>", "text/html")
                if len(called_urls) == 3:
                    raise httpx.ReadTimeout("Timed out")
                if "/create/brat" in url:
                    return _make_httpx_response(200, PNG_BYTES, "image/png")
                if "/upload/uguuse" in url:
                    return _make_httpx_response(200, '{"success": true, "result": {"url": "https://a.uguu.se/a.png"}}')
                return _make_httpx_response(200, '{"success": true, "data": "async_hf_ok"}')

            async with AsyncNaze(api_key="nz_live_test", fallback_cooldown=60.0) as client:
                client._httpx_client.request = AsyncMock(side_effect=fake_async_request)

                # Call 1: 530 HTML -> falls back to HF Space
                r1 = await client.search.tiktok(query="python")
                self.assertEqual(r1.data, "async_hf_ok")
                self.assertEqual([u for _, u in called_urls[:2]], [
                    "https://naze.dev/api/v1/search/tiktok",
                    "https://nazedev-api.hf.space/search/tiktok",
                ])

                # Reset cooldown and test GET timeout failover
                client._primary_unhealthy_until = 0.0
                r2 = await client.search.tiktok(query="asyncio")
                self.assertEqual(r2.data, "async_hf_ok")
                self.assertEqual([u for _, u in called_urls[2:4]], [
                    "https://naze.dev/api/v1/search/tiktok",
                    "https://nazedev-api.hf.space/search/tiktok",
                ])

                # Async binary media output
                img = await client.create.brat(text="async")
                self.assertTrue(img.is_media)
                self.assertEqual(img.content, PNG_BYTES)

                # Async multipart upload
                up = await client.upload.uguuse(file=PNG_BYTES)
                self.assertTrue(up.success)
                self.assertEqual(up.result.url, "https://a.uguu.se/a.png")

        asyncio.run(run_async_checks())

    def test_cloudflare_json_502_triggers_failover_sync_and_async(self):
        cf_json_502 = json.dumps({
            "type": "https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-502/",
            "title": "Error 502: Bad gateway",
            "status": 502,
            "detail": "The origin web server returned an invalid or incomplete response to Cloudflare.",
            "error_code": 502,
            "error_name": "origin_bad_gateway",
            "error_category": "origin",
            "ray_id": "a734289b985537b5",
            "zone": "naze.dev",
            "cloudflare_error": True,
            "retryable": True,
            "retry_after": 60,
        })

        # 1. Sync Naze: Cloudflare JSON 502 -> fails over to HF Space
        calls = []

        def cf_502_then_ok(method, url, **kwargs):
            calls.append(url)
            if url.startswith(DEFAULT_BASE_URL):
                return _make_httpx_response(502, cf_json_502, "application/json; charset=utf-8", {"retry-after": "60"})
            return _make_httpx_response(200, '{"success": true, "code": 200, "result": {"name": "Indonesia"}}')

        with Naze(api_key="nz_live_cfjson", fallback_cooldown=60.0) as client:
            client._httpx_client.request = MagicMock(side_effect=cf_502_then_ok)
            res = client.games.tebakbendera()
            self.assertTrue(res.success)
            self.assertEqual(res.result.name, "Indonesia")
            self.assertEqual(calls, [
                f"{DEFAULT_BASE_URL}/games/tebakbendera",
                f"{DEFAULT_FALLBACK_BASE_URL}/games/tebakbendera",
            ])

        # 2. Fallback disabled: Cloudflare JSON 502 surfaces RFC 7807 `detail` message
        with Naze(api_key="nz_live_cfjson", fallback_base_url=None) as client:
            client._httpx_client.request = MagicMock(
                return_value=_make_httpx_response(502, cf_json_502, "application/json; charset=utf-8")
            )
            with self.assertRaises(UpstreamError) as ctx:
                client.games.tebakbendera()
            self.assertIn("origin web server", ctx.exception.message)

        # 3. AsyncNaze: Cloudflare JSON 502 -> fails over to HF Space
        async def run_async_cf():
            acalls = []

            async def async_cf_502_then_ok(method, url, **kwargs):
                acalls.append(url)
                if url.startswith(DEFAULT_BASE_URL):
                    return _make_httpx_response(502, cf_json_502, "application/json; charset=utf-8")
                return _make_httpx_response(200, '{"success": true, "result": {"ok": True}}'.replace("True", "true"))

            async with AsyncNaze(api_key="nz_live_cfjson", fallback_cooldown=60.0) as aclient:
                aclient._httpx_client.request = AsyncMock(side_effect=async_cf_502_then_ok)
                r = await aclient.games.tebakbendera()
                self.assertTrue(r.success)
                self.assertEqual(len(acalls), 2)

        asyncio.run(run_async_cf())


if __name__ == "__main__":
    unittest.main()
