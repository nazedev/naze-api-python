"""
Unit and integration tests for the Naze API Python SDK.
"""

import asyncio
import io
import unittest
import urllib.error
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from naze import (
    Naze,
    AsyncNaze,
    NazeResponse,
    DEFAULT_BASE_URL,
    DEFAULT_FALLBACK_BASE_URL,
)
from naze.exceptions import (
    NazeApiError,
    AuthenticationError,
    RateLimitError,
    NazeConnectionError,
)
from naze.services import _to_endpoint_name


def _make_httpx_response(status_code: int, text: str, content_type: str = "application/json", extra_headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    headers = {"content-type": content_type}
    if extra_headers:
        headers.update(extra_headers)
    resp.headers = headers
    return resp


class TestNazeSDK(unittest.TestCase):

    def test_endpoint_name_mapping(self):
        self.assertEqual(_to_endpoint_name("arti_mimpi"), "arti-mimpi")
        self.assertEqual(_to_endpoint_name("hari_baik"), "hari-baik")
        self.assertEqual(_to_endpoint_name("nik_checker"), "nik-checker")
        self.assertEqual(_to_endpoint_name("qr_code"), "qrcode")
        self.assertEqual(_to_endpoint_name("clean_url"), "cleanurl")
        self.assertEqual(_to_endpoint_name("check_ml"), "check/ml")
        self.assertEqual(_to_endpoint_name("custom_endpoint"), "custom-endpoint")

    def test_client_init_and_failover_defaults(self):
        with Naze(api_key="nz_test_key_123") as client:
            self.assertEqual(client.api_key, "nz_test_key_123")
            self.assertEqual(client.base_url, DEFAULT_BASE_URL)
            self.assertEqual(client.fallback_base_url, DEFAULT_FALLBACK_BASE_URL)
            self.assertEqual(client.default_headers["x-api-key"], "nz_test_key_123")
            self.assertEqual(client.default_headers["apikey"], "nz_test_key_123")

            # Check all 30 category services exist
            categories = [
                "ai", "animals", "anime", "bypass", "create", "developer",
                "download", "education", "entertainment", "ephoto360", "finance",
                "games", "geography", "health", "media", "music", "news",
                "other", "photofunia", "primbon", "random", "religion", "search",
                "social", "sports", "text", "textpro", "tools", "upload", "weather",
            ]
            for cat in categories:
                self.assertTrue(hasattr(client, cat), f"Missing service: {cat}")

            # Check aliases
            self.assertEqual(client.downloader, client.download)
            self.assertEqual(client.uploader, client.upload)
            self.assertTrue(hasattr(client, "auth"))

        # Explicit opt-out disables fallback
        with Naze(fallback_base_url=None) as disabled_none:
            self.assertIsNone(disabled_none.fallback_base_url)
        with Naze(fallback_base_url="") as disabled_empty:
            self.assertIsNone(disabled_empty.fallback_base_url)

        # Custom base_url does not auto-route to HF unless fallback_base_url is explicitly passed
        with Naze(base_url="http://localhost:7860/") as local_client:
            self.assertEqual(local_client.base_url, "http://localhost:7860")
            self.assertIsNone(local_client.fallback_base_url)

        with Naze(
            base_url="http://localhost:7860/",
            fallback_base_url="https://backup.example.com/",
        ) as custom_fb:
            self.assertEqual(custom_fb.fallback_base_url, "https://backup.example.com")

    def test_response_wrapper(self):
        payload = {
            "success": True,
            "message": "Operation successful",
            "data": {
                "title": "Sample Title",
                "count": 42
            }
        }
        res = NazeResponse(payload, status_code=200)

        # Attribute access
        self.assertTrue(res.success)
        self.assertEqual(res.message, "Operation successful")
        self.assertEqual(res.data.title, "Sample Title")
        self.assertEqual(res.data.count, 42)

        # Dictionary access
        self.assertEqual(res["success"], True)
        self.assertEqual(res["data"]["count"], 42)
        self.assertIn("message", res)
        self.assertEqual(res.json(), payload)

    def test_error_handling(self):
        with Naze() as client:
            # Test 401 raises AuthenticationError
            with self.assertRaises(AuthenticationError):
                client._handle_response(401, '{"message": "Unauthorized"}', {})

            # Test 429 raises RateLimitError
            with self.assertRaises(RateLimitError) as ctx:
                client._handle_response(429, '{"message": "Rate limit exceeded"}', {"Retry-After": "60"})
            self.assertEqual(ctx.exception.retry_after, 60)

            # Test 500 raises NazeApiError
            with self.assertRaises(NazeApiError):
                client._handle_response(500, '{"message": "Internal Server Error"}', {})

    def test_sync_httpx_failover_on_cf_530_sticky_cooldown_and_recovery(self):
        called_urls = []

        def fake_request(method, url, **kwargs):
            called_urls.append(url)
            if url.startswith(DEFAULT_BASE_URL) and len(called_urls) == 1:
                # Home STB/Nginx offline -> Cloudflare returns 530 HTML Error 1033
                return _make_httpx_response(530, "<html>Error 1033 Argo Tunnel error</html>", "text/html")
            return _make_httpx_response(200, '{"success": true, "data": {"ok": true}}', "application/json")

        with Naze(api_key="nz_live_test", fallback_cooldown=60.0) as client:
            client._httpx_client.request = MagicMock(side_effect=fake_request)

            # 1st call: hits naze.dev -> 530 -> seamlessly falls back to HF Space
            res1 = client.download.tiktok(url="https://vt.tiktok.com/abc")
            self.assertTrue(res1.success)
            self.assertEqual(called_urls, [
                "https://naze.dev/api/v1/download/tiktok",
                "https://nazedev-api.hf.space/download/tiktok",
            ])

            # 2nd call during 60s sticky cooldown: goes straight to HF Space (1 HTTP call only)
            res2 = client.download.tiktok(url="https://vt.tiktok.com/def")
            self.assertTrue(res2.success)
            self.assertEqual(len(called_urls), 3)
            self.assertEqual(called_urls[2], "https://nazedev-api.hf.space/download/tiktok")

            # Simulate cooldown expiry -> automatically probes primary naze.dev and recovers
            client._primary_unhealthy_until = 0.0
            res3 = client.download.tiktok(url="https://vt.tiktok.com/ghi")
            self.assertTrue(res3.success)
            self.assertEqual(len(called_urls), 4)
            self.assertEqual(called_urls[3], "https://naze.dev/api/v1/download/tiktok")

    def test_sync_failover_rules_html_vs_json_and_network_errors(self):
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

        # B. HTML 502 Bad Gateway (Cloudflare/Nginx down) -> fails over to HF Space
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

        # C. JSON 502 from backend endpoint itself -> MUST NOT failover (prevents double-hit)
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
            with self.assertRaises(NazeApiError) as ctx:
                client.download.savetube(url="https://youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertEqual(ctx.exception.status_code, 502)
            self.assertEqual(len(calls), 1, "JSON 502 from backend must not trigger failover")

        # D. 401 / 429 -> MUST NOT failover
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

            def getcode(self):
                return self._code

            def read(self):
                return self._body

            def info(self):
                return {"Content-Type": "application/json"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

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

    def test_async_naze_failover_on_530_and_timeout(self):
        async def run_async_checks():
            called_urls = []

            async def fake_async_request(method, url, **kwargs):
                called_urls.append(url)
                if len(called_urls) == 1:
                    return _make_httpx_response(530, "<html>Cloudflare 530</html>", "text/html")
                if len(called_urls) == 3:
                    raise httpx.ReadTimeout("Timed out")
                return _make_httpx_response(200, '{"success": true, "data": "async_hf_ok"}')

            async with AsyncNaze(api_key="nz_live_test", fallback_cooldown=60.0) as client:
                client._httpx_client.request = AsyncMock(side_effect=fake_async_request)

                # Call 1: 530 HTML -> falls back to HF Space
                r1 = await client.search.tiktok(query="python")
                self.assertEqual(r1.data, "async_hf_ok")
                self.assertEqual(called_urls[:2], [
                    "https://naze.dev/api/v1/search/tiktok",
                    "https://nazedev-api.hf.space/search/tiktok",
                ])

                # Reset cooldown and test timeout failover
                client._primary_unhealthy_until = 0.0
                r2 = await client.search.tiktok(query="asyncio")
                self.assertEqual(r2.data, "async_hf_ok")
                self.assertEqual(called_urls[2:4], [
                    "https://naze.dev/api/v1/search/tiktok",
                    "https://nazedev-api.hf.space/search/tiktok",
                ])

        asyncio.run(run_async_checks())


if __name__ == "__main__":
    unittest.main()
