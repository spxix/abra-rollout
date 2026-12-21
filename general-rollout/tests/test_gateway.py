"""Gateway transport, independent session identity and isolated pool binding."""

import io
import json
import unittest
from uuid import UUID
from benchmarks._llm_judge import configured, stream_body, stream_result
from configs.service import DIGEST_HEADER, GATEWAY_URL, gateway_headers
from core.assets import binding
from benchmarks import adapter


class Gateway(unittest.TestCase):
    def test_sessions(self):
        self.assertFalse(gateway_headers({"baseUrl": "https://example.org/v1"}))
        sessions = {
            UUID(gateway_headers({"baseUrl": GATEWAY_URL})[DIGEST_HEADER])
            for _ in range(8)
        }
        self.assertEqual(len(sessions), 8)

    def test_stream(self):
        body = configured({"messages": []})
        data = json.loads(stream_body(json.dumps(body)))
        self.assertTrue(data.pop("stream"))
        self.assertEqual(data.pop("stream_options"), {"include_usage": True})
        self.assertEqual(data, body)
        self.assertEqual(
            (
                body["max_completion_tokens"],
                body["temperature"],
                body["reasoning_effort"],
            ),
            (32768, 0, "minimal"),
        )
        raw = (
            b'data: {"model":"m","choices":[{"delta":{"reasoning_content":"B"}}]}\n\n'
            b'data: {"model":"m","choices":[{"delta":{"content":"A"},"finish_reason":"stop"}]}\n\n'
        )
        result = stream_result(io.BytesIO(raw + b"data: [DONE]\n\n"), 0, {})
        self.assertEqual(result["content"], "A")
        with self.assertRaises(ValueError):
            stream_result(io.BytesIO(raw), 0, {})

    def test_pools(self):
        lock = adapter("sand_math", binding("sand_math"))[1]
        self.assertEqual(lock["pool_index"]["audit_sha256"], lock["audit_sha256"])
        self.assertNotEqual(
            lock["audit_sha256"], binding("deepmath")["pool_index"]["audit_sha256"]
        )
