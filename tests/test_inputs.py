"""What the client refuses, hides and escapes."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

import httpx

from shrinkee import AsyncShrinkeeClient, ShrinkeeApiError, ShrinkeeClient
from shrinkee.responses import retry_after_seconds


class _Recorder:
    """A transport that answers every request with an image and keeps what was sent."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def client(self) -> AsyncShrinkeeClient:
        transport = httpx.MockTransport(self._answer)
        return AsyncShrinkeeClient("test-key", http_client=httpx.AsyncClient(transport=transport))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        return httpx.Response(200, content=b"image", headers={"Content-Type": "image/webp"})


class KeyTests(unittest.TestCase):
    def test_the_key_is_not_shown(self) -> None:
        for client in (ShrinkeeClient("secret-key-value"), AsyncShrinkeeClient("secret-key-value")):
            shown = f"{client!r} {vars(client)!r}"
            self.assertNotIn("secret-key-value", shown)
        self.assertNotIn("secret-key-value", repr(vars(ShrinkeeClient("secret-key-value")._async)))


class InputTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.recorder = _Recorder()
        self.client = self.recorder.client()

    async def test_a_missing_file_raises_the_usual_exception(self) -> None:
        with self.assertRaises(FileNotFoundError):
            await self.client.process("no-such-file.png")
        self.assertEqual(self.recorder.requests, [])

    async def test_a_missing_file_of_a_run_is_an_invalid_request(self) -> None:
        results = [item async for item in self.client.process_many(["no-such-file.png"])]
        assert results[0].error is not None
        self.assertEqual(results[0].error.code, "INVALID_REQUEST")
        self.assertIn("no-such-file.png", results[0].error.message)
        self.assertEqual(self.recorder.requests, [])

    async def test_an_empty_input_is_refused_before_any_request(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "empty.png")
            open(path, "wb").close()
            for empty in (b"", io.BytesIO(), path):
                with self.assertRaises(ShrinkeeApiError) as caught:
                    await self.client.optimize(empty)
                self.assertEqual(caught.exception.code, "INVALID_REQUEST")
        self.assertEqual(self.recorder.requests, [])

    async def test_the_file_name_is_escaped_in_the_multipart_header(self) -> None:
        stream = io.BytesIO(b"image")
        stream.name = 'a"b\r\nc.png'
        await self.client.process(stream)
        body = self.recorder.requests[0].content
        self.assertIn(b'filename="a%22b%0D%0Ac.png"', body)

    async def test_an_option_of_the_other_operation_is_refused(self) -> None:
        with self.assertRaises(TypeError):
            self.client.process_many([b"image"], operation="optimize", width=10)
        with self.assertRaises(TypeError):
            self.client.process_many([b"image"], operation="resize", width=10, max_width=10)
        with self.assertRaises(TypeError):
            await self.client.process(b"image", max_widht=10)  # type: ignore[call-arg]
        self.assertEqual(self.recorder.requests, [])

    async def test_a_failing_callback_starts_no_further_file(self) -> None:
        def fail(_result: Any) -> None:
            raise RuntimeError("callback broke")

        with self.assertRaisesRegex(RuntimeError, "callback broke"):
            async for _ in self.client.process_many([b"a", b"b", b"c"], concurrency=1, on_result=fail):
                pass
        self.assertEqual(len(self.recorder.requests), 1)


class RetryAfterTests(unittest.TestCase):
    def test_only_digits_count_as_a_number(self) -> None:
        self.assertEqual(retry_after_seconds(" 3 "), 3)
        for text in (None, "", "1.5", "-1", "inf", "1e3", "soon"):
            self.assertIsNone(retry_after_seconds(text), text)

    def test_an_http_date_is_seconds_from_now(self) -> None:
        later = datetime.now(timezone.utc) + timedelta(seconds=90)
        seconds = retry_after_seconds(format_datetime(later, usegmt=True))
        assert seconds is not None
        self.assertTrue(80 < seconds <= 90, seconds)


if __name__ == "__main__":
    unittest.main()
