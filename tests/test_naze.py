"""
Unit and integration tests for the Naze API Python SDK.
"""

import unittest
from naze import Naze, NazeResponse
from naze.exceptions import NazeApiError, AuthenticationError, RateLimitError
from naze.services import _to_endpoint_name


class TestNazeSDK(unittest.TestCase):

    def test_endpoint_name_mapping(self):
        self.assertEqual(_to_endpoint_name("arti_mimpi"), "arti-mimpi")
        self.assertEqual(_to_endpoint_name("hari_baik"), "hari-baik")
        self.assertEqual(_to_endpoint_name("nik_checker"), "nik-checker")
        self.assertEqual(_to_endpoint_name("qr_code"), "qrcode")
        self.assertEqual(_to_endpoint_name("clean_url"), "cleanurl")
        self.assertEqual(_to_endpoint_name("check_ml"), "check/ml")
        self.assertEqual(_to_endpoint_name("custom_endpoint"), "custom-endpoint")

    def test_client_init(self):
        client = Naze(api_key="nz_test_key_123")
        self.assertEqual(client.api_key, "nz_test_key_123")
        self.assertEqual(client.base_url, "https://naze.dev/api/v1")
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
        client = Naze()
        
        # Test 401 raises AuthenticationError
        with self.assertRaises(AuthenticationError):
            client._handle_response(401, '{"message": "Unauthorized"}', {})

        # Test 429 raises RateLimitError
        with self.assertRaises(RateLimitError) as ctx:
            client._handle_response(429, '{"message": "Rate limit exceeded"}', {"retry-after": "60"})
        self.assertEqual(ctx.exception.retry_after, 60)

        # Test 500 raises NazeApiError
        with self.assertRaises(NazeApiError):
            client._handle_response(500, '{"message": "Internal Server Error"}', {})


if __name__ == "__main__":
    unittest.main()
