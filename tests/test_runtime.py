"""How the client behaves where it runs: in a running event loop, with a slow reader, a slow answer, many files."""

from __future__ import annotations

import _thread
import asyncio
import copy
import pickle
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from shrinkee import AsyncShrinkeeClient, FileResult, ImageResult, ShrinkeeApiError, ShrinkeeClient


class _Api:
    """A local server. ``pieces`` greater than one sends the answer slowly, ``pause`` seconds apart."""

    def __init__(self) -> None:
        self.pieces = 1
        self.pause = 0.0
        self.requests = 0
        self.connections: set[int] = set()
        api = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:  # noqa: N802
                self.rfile.read(int(self.headers["Content-Length"]))
                api.requests += 1
                api.connections.add(self.client_address[1])
                self.send_response(200)
                self.send_header("Content-Type", "image/webp")
                self.send_header("Content-Length", str(api.pieces))
                self.end_headers()
                try:
                    for _ in range(api.pieces):
                        time.sleep(api.pause)
                        self.wfile.write(b"x")
                        self.wfile.flush()
                except OSError:
                    pass  # The client gave up.

            def log_message(self, fmt: str, *args: object) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _client_threads() -> list[str]:
    return [thread.name for thread in threading.enumerate() if thread.name == "shrinkee"]


class _ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = _Api()
        self.addCleanup(self.api.close)


class RunningLoopTests(_ApiTest):
    def test_every_blocking_call_works_inside_a_running_loop(self) -> None:
        client = ShrinkeeClient("test-key", base_url=self.api.url)

        async def cell() -> list[int]:
            sizes = [
                len(client.optimize(b"image").data),
                len(client.process(b"image").data),
                len(client.resize(b"image", width=10).data),
            ]
            sizes += [len(item.result.data) for item in client.process_many([b"image"]) if item.result]
            return sizes

        self.assertEqual(asyncio.run(cell()), [1, 1, 1, 1])
        self.assertEqual(_client_threads(), [])

    def test_closing_a_run_before_the_first_result_sends_nothing(self) -> None:
        results = ShrinkeeClient("test-key", base_url=self.api.url).process_many([b"image"] * 3)
        results.close()
        self.assertEqual(self.api.requests, 0)
        self.assertEqual(_client_threads(), [])

    def test_a_keyboard_interrupt_in_the_callback_reaches_the_caller(self) -> None:
        client = ShrinkeeClient("test-key", base_url=self.api.url)

        seen: list[FileResult] = []

        # One Ctrl+C: of several interrupts only one can reach the caller, and asyncio logs the others.
        def interrupt(result: FileResult) -> None:
            seen.append(result)
            if len(seen) == 1:
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            list(client.process_many([b"image"] * 3, on_result=interrupt))
        self.assertEqual(_client_threads(), [])


class SlowReaderTests(_ApiTest):
    def test_no_image_starts_until_the_next_result_is_asked_for(self) -> None:
        results = ShrinkeeClient("test-key", base_url=self.api.url).process_many([b"image"] * 40, concurrency=4)
        next(results)
        time.sleep(1)
        self.assertLessEqual(self.api.requests, 4)
        results.close()
        self.assertLessEqual(self.api.requests, 4)

    def test_leaving_an_async_loop_starts_no_more_images(self) -> None:
        async def run() -> None:
            client = AsyncShrinkeeClient("test-key", base_url=self.api.url)
            async for _item in client.process_many([b"image"] * 40, concurrency=4):
                break
            await asyncio.sleep(0.5)

        asyncio.run(run())
        self.assertLessEqual(self.api.requests, 4)


class TimeLimitTests(_ApiTest):
    def setUp(self) -> None:
        super().setUp()
        self.api.pieces, self.api.pause = 10, 0.3

    def test_the_limit_covers_the_whole_attempt(self) -> None:
        client = ShrinkeeClient("test-key", base_url=self.api.url, timeout=1, max_retries=0)
        started = time.monotonic()
        with self.assertRaises(ShrinkeeApiError) as caught:
            client.optimize(b"image")
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(caught.exception.code, "NETWORK_ERROR")

    def test_an_attempt_that_takes_too_long_is_retried(self) -> None:
        client = ShrinkeeClient("test-key", base_url=self.api.url, timeout=0.5, max_retries=1)
        with self.assertRaises(ShrinkeeApiError):
            client.optimize(b"image")
        self.assertEqual(self.api.requests, 2)

    def test_ctrl_c_ends_a_waiting_call(self) -> None:
        client = ShrinkeeClient("test-key", base_url=self.api.url)
        threading.Timer(0.5, _thread.interrupt_main).start()
        started = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            client.optimize(b"image")
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(_client_threads(), [])


class ConnectionTests(_ApiTest):
    def test_one_run_shares_one_pool(self) -> None:
        results = list(ShrinkeeClient("test-key", base_url=self.api.url).process_many([b"image"] * 200))
        self.assertEqual(len(results), 200)
        self.assertLessEqual(len(self.api.connections), 6)

    def test_one_async_run_shares_one_pool(self) -> None:
        async def run() -> int:
            client = AsyncShrinkeeClient("test-key", base_url=self.api.url)
            return len([item async for item in client.process_many([b"image"] * 200)])

        self.assertEqual(asyncio.run(run()), 200)
        self.assertLessEqual(len(self.api.connections), 6)


class ValueTests(unittest.TestCase):
    def test_an_error_survives_pickle_and_copy(self) -> None:
        error = ShrinkeeApiError(
            "busy", code="SERVER_BUSY", status=429, details={"a": 1}, retry_after=2.0, request_id="req_1"
        )
        for other in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
            self.assertIsInstance(other, ShrinkeeApiError)
            self.assertEqual(vars(other), vars(error))
            self.assertEqual(str(other), "busy")

    def test_a_result_is_printed_without_the_picture(self) -> None:
        result = ImageResult(b"\x00" * 1_000_000, "image/webp", "req_1")
        for value in (result, FileResult("a.jpg", ok=True, result=result)):
            shown: Any = repr(value)
            self.assertIn("<1000000 bytes>", shown)
            self.assertLess(len(shown), 300)


if __name__ == "__main__":
    unittest.main()
