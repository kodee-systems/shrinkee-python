"""Stub-server tests for the current public contract. No production calls."""

from __future__ import annotations

import asyncio
import io
import json
import os
import tempfile
import threading
import time
import unittest
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from shrinkee import MAX_FILE_BYTES, AsyncShrinkeeClient, ShrinkeeApiError, ShrinkeeClient


def _parse_multipart(content_type: str, body: bytes) -> dict[str, Any]:
    marker = "boundary="
    if marker not in content_type:
        raise AssertionError(content_type)
    boundary = content_type.split(marker, 1)[1].split(";", 1)[0].strip().strip('"')
    delimiter = ("--" + boundary).encode()
    fields: dict[str, str] = {}
    files: list[bytes] = []
    names: list[str] = []
    for raw in body.split(delimiter):
        chunk = raw.strip(b"\r\n")
        if not chunk or chunk == b"--":
            continue
        if chunk.endswith(b"--"):
            chunk = chunk[:-2].rstrip(b"\r\n")
        if b"\r\n\r\n" not in chunk:
            continue
        header, data = chunk.split(b"\r\n\r\n", 1)
        if data.endswith(b"\r\n"):
            data = data[:-2]
        text = header.decode("utf-8", "replace")
        if 'name="' not in text:
            continue
        name = text.split('name="', 1)[1].split('"', 1)[0]
        names.append(name)
        if name == "file":
            files.append(data)
        else:
            fields[name] = data.decode("utf-8")
    return {"fields": fields, "files": files, "names": names}


class _State:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.inflight = 0
        self.max_inflight = 0
        self.delay = 0.0
        self.answer: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None
        self.pulls: list[int] | None = None
        self.seen_at_first: list[int] | None = None


def _handler(state: _State) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802
            self._handle()

        def do_POST(self) -> None:  # noqa: N802
            self._handle()

        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length else b""
            with state.lock:
                state.inflight += 1
                state.max_inflight = max(state.max_inflight, state.inflight)
                record = {
                    "method": self.command,
                    "path": self.path.split("?", 1)[0],
                    "headers": {key.lower(): value for key, value in self.headers.items()},
                    "body": body,
                    "content_type": self.headers.get("Content-Type", ""),
                }
                state.calls.append(record)
                if len(state.calls) == 1 and state.seen_at_first is None and state.pulls is not None:
                    state.seen_at_first = list(state.pulls)
            try:
                if state.delay:
                    time.sleep(state.delay)
                scripted = state.answer(record) if state.answer else None
                if scripted is None:
                    scripted = {
                        "status": 200,
                        "headers": {"Content-Type": "image/webp", "X-Request-Id": "req_test"},
                        "body": b"ok-image",
                    }
                payload = scripted["body"]
                if isinstance(payload, str):
                    payload = payload.encode()
                self.send_response(scripted["status"])
                for key, value in scripted.get("headers", {}).items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            finally:
                with state.lock:
                    state.inflight -= 1

        def log_message(self, fmt: str, *args: object) -> None:
            return

    return Handler


class ContractTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.state = _State()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        port = self.server.server_address[1]
        self.client = AsyncShrinkeeClient("test-key", base_url=f"http://127.0.0.1:{port}", timeout=10)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _form(self, index: int = 0) -> dict[str, Any]:
        call = self.state.calls[index]
        return _parse_multipart(str(call["content_type"]), call["body"])

    async def test_process_and_resize_field_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "photo.png")
            with open(path, "wb") as handle:
                handle.write(b"png-bytes")
            processed = await self.client.process(
                path,
                format="webp",
                quality=80,
                max_width=640,
                max_height=480,
            )
            resized = await self.client.resize(
                io.BytesIO(b"stream-bytes"),
                width=320,
                height=240,
                resize_mode="cover",
                format="jpeg",
                quality=70,
            )
        self.assertEqual(processed.data, b"ok-image")
        self.assertEqual(processed.content_type, "image/webp")
        self.assertEqual(processed.request_id, "req_test")
        self.assertFalse(processed.original_kept)
        self.assertEqual(resized.data, b"ok-image")
        self.assertEqual(self.state.calls[0]["path"], "/v1/process")
        self.assertEqual(self.state.calls[1]["path"], "/v1/resize")
        process_form = self._form(0)
        resize_form = self._form(1)
        self.assertEqual(process_form["files"], [b"png-bytes"])
        self.assertEqual(
            process_form["fields"], {"format": "webp", "quality": "80", "max_width": "640", "max_height": "480"}
        )
        self.assertEqual(resize_form["files"], [b"stream-bytes"])
        self.assertEqual(
            resize_form["fields"],
            {"width": "320", "height": "240", "resize_mode": "cover", "format": "jpeg", "quality": "70"},
        )
        for call in self.state.calls:
            headers = call["headers"]
            assert isinstance(headers, dict)
            self.assertEqual(headers.get("authorization"), "Bearer test-key")
            self.assertGreaterEqual(len(str(headers.get("idempotency-key"))), 8)
        self.assertNotIn("without_enlargement", resize_form["names"])
        self.assertNotIn("contract", process_form["names"])

    async def test_optimize_alias_and_bytes_input(self) -> None:
        result = await self.client.optimize(b"raw-bytes", format="png")
        self.assertEqual(result.data, b"ok-image")
        self.assertEqual(self.state.calls[0]["path"], "/v1/optimize")
        self.assertEqual(self._form()["files"], [b"raw-bytes"])
        self.assertEqual(self._form()["fields"], {"format": "png"})

    async def test_format_jxl_is_accepted(self) -> None:
        await self.client.process(b"img", format="jxl", quality=75)
        self.assertEqual(self._form()["fields"]["format"], "jxl")

    async def test_quality_bounds(self) -> None:
        for bad in (0, 101, True, 80.5):
            with self.assertRaises(ShrinkeeApiError) as caught:
                await self.client.process(b"img", quality=bad)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.code, "INVALID_REQUEST")
        self.assertEqual(self.state.calls, [])
        await self.client.process(b"img", quality=1)
        await self.client.process(b"img", quality=100)
        self.assertEqual(self._form(0)["fields"]["quality"], "1")
        self.assertEqual(self._form(1)["fields"]["quality"], "100")

    async def test_idempotency_key_is_generated_and_reused(self) -> None:
        def respond(record: dict[str, Any]) -> dict[str, Any] | None:
            if len(self.state.calls) == 1:
                return {
                    "status": 429,
                    "headers": {
                        "Content-Type": "application/json",
                        "Retry-After": "1",
                    },
                    "body": json.dumps({"error": {"code": "SERVER_BUSY", "message": "busy", "details": {}}}),
                }
            return None

        self.state.answer = respond
        result = await self.client.optimize(b"img")
        self.assertEqual(result.data, b"ok-image")
        self.assertEqual(len(self.state.calls), 2)
        first = self.state.calls[0]["headers"]
        second = self.state.calls[1]["headers"]
        assert isinstance(first, dict) and isinstance(second, dict)
        key = str(first["idempotency-key"])
        self.assertEqual(key, second["idempotency-key"])
        self.assertRegex(key, r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")

    async def test_retry_429_then_200(self) -> None:
        def respond(record: dict[str, Any]) -> dict[str, Any] | None:
            if len(self.state.calls) == 1:
                return {
                    "status": 429,
                    "headers": {"Content-Type": "application/json", "Retry-After": "1"},
                    "body": json.dumps({"error": {"code": "SERVER_BUSY", "message": "busy", "details": {}}}),
                }
            return None

        self.state.answer = respond
        started = time.monotonic()
        result = await self.client.process(b"img")
        self.assertGreaterEqual(time.monotonic() - started, 0.9)
        self.assertEqual(result.data, b"ok-image")
        self.assertEqual(len(self.state.calls), 2)

    async def test_retry_503_time_limit_then_200(self) -> None:
        def respond(record: dict[str, Any]) -> dict[str, Any] | None:
            if len(self.state.calls) == 1:
                return {
                    "status": 503,
                    "headers": {"Content-Type": "application/json", "Retry-After": "0"},
                    "body": json.dumps({"error": {"code": "TIME_LIMIT", "message": "slow", "details": {}}}),
                }
            return None

        self.state.answer = respond
        result = await self.client.resize(b"img", width=10)
        self.assertEqual(result.data, b"ok-image")
        self.assertEqual(self.state.calls[0]["path"], "/v1/resize")
        self.assertEqual(len(self.state.calls), 2)

    async def test_error_envelope_is_parsed(self) -> None:
        self.state.answer = lambda record: {
            "status": 422,
            "headers": {"Content-Type": "application/json", "X-Request-Id": "req_9", "Retry-After": "3"},
            "body": json.dumps(
                {"error": {"code": "HTTP_INVALID_IMAGE", "message": "not an image", "details": {"reason": "header"}}}
            ),
        }
        with self.assertRaises(ShrinkeeApiError) as caught:
            await self.client.process(b"img")
        error = caught.exception
        self.assertEqual(error.status, 422)
        self.assertEqual(error.code, "HTTP_INVALID_IMAGE")
        self.assertEqual(error.message, "not an image")
        self.assertEqual(error.details, {"reason": "header"})
        self.assertEqual(error.request_id, "req_9")
        self.assertEqual(error.retry_after, 3)

    async def test_process_many_401_is_fatal(self) -> None:
        self.state.answer = lambda record: {
            "status": 401,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": {"code": "E_AUTH_INVALID_API_KEY", "message": "rejected", "details": {}}}),
        }
        results = [
            item
            async for item in self.client.process_many([b"one", b"two", b"three"], operation="optimize", concurrency=1)
        ]
        self.assertEqual(len(self.state.calls), 1)
        self.assertEqual([item.id for item in results], ["0", "1", "2"])
        self.assertFalse(results[0].ok)
        assert results[0].error is not None
        self.assertEqual(results[0].error.status, 401)
        self.assertEqual(results[0].error.code, "E_AUTH_INVALID_API_KEY")
        for item in results[1:]:
            self.assertFalse(item.ok)
            assert item.error is not None
            self.assertEqual(item.error.code, "ABORTED_AFTER_FATAL")
            self.assertEqual(item.error.details["code"], "E_AUTH_INVALID_API_KEY")

    async def test_process_many_concurrency_cap(self) -> None:
        self.state.delay = 0.3
        results = [item async for item in self.client.process_many([b"x"] * 8, concurrency=2)]
        self.assertEqual(len(results), 8)
        self.assertTrue(all(item.ok for item in results))
        self.assertEqual(self.state.max_inflight, 2)
        self.assertEqual(len(self.state.calls), 8)

    async def test_process_many_is_lazy(self) -> None:
        pulls: list[int] = []
        self.state.pulls = pulls

        def generate() -> Iterator[bytes]:
            for index in range(4):
                pulls.append(index)
                yield f"part-{index}".encode()

        self.state.delay = 0.2
        agen = self.client.process_many(generate(), concurrency=1)
        first = await agen.__anext__()
        self.assertTrue(first.ok)
        self.assertEqual(self.state.seen_at_first, [0])
        await agen.aclose()

    async def test_process_many_rejects_file_over_50_mib_before_request(self) -> None:
        class Huge(io.BytesIO):
            """A stream that reports more than 50 MiB and must not be read."""

            position = 0

            def tell(self) -> int:
                return self.position

            def seek(self, offset: int, whence: int = 0) -> int:
                self.position = MAX_FILE_BYTES + 1 if whence == os.SEEK_END else offset
                return self.position

            def read(self, size: int | None = -1) -> bytes:
                raise AssertionError("the file was read")

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "huge.bin")
            with open(path, "wb") as handle:
                handle.truncate(MAX_FILE_BYTES + 1)
            results = [item async for item in self.client.process_many([path, Huge()], concurrency=2)]
        self.assertEqual(self.state.calls, [])
        self.assertEqual(len(results), 2)
        for item in results:
            self.assertFalse(item.ok)
            assert item.error is not None
            self.assertEqual(item.error.code, "HTTP_LIMIT_EXCEEDED")
            self.assertEqual(item.error.status, 413)
            self.assertEqual(item.error.details["size_bytes"], MAX_FILE_BYTES + 1)
            self.assertTrue(item.error.details["local"])

    async def test_whoami_workspace_name(self) -> None:
        self.state.answer = lambda record: {
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(
                {
                    "userId": "user_1",
                    "apiKeyId": "key_1",
                    "accountId": "acct_1",
                    "organization": "Kodee",
                    "workspaceId": "ws_1",
                    "workspaceName": "Acme",
                }
            ),
        }
        identity = await self.client.whoami()
        self.assertEqual(identity.workspace_name, "Acme")
        self.assertEqual(identity.workspace_id, "ws_1")
        self.assertEqual(self.state.calls[0]["method"], "GET")
        self.assertEqual(self.state.calls[0]["path"], "/v1/whoami")
        headers = self.state.calls[0]["headers"]
        assert isinstance(headers, dict)
        self.assertNotIn("idempotency-key", headers)

    async def test_many_files_retry_budget_is_five(self) -> None:
        self.state.answer = lambda record: {
            "status": 503,
            "headers": {"Content-Type": "application/json", "Retry-After": "0"},
            "body": json.dumps({"error": {"code": "TIME_LIMIT", "message": "slow", "details": {}}}),
        }
        results = [item async for item in self.client.process_many([b"img"])]
        self.assertEqual(len(self.state.calls), 6)
        assert results[0].error is not None
        self.assertEqual(results[0].error.code, "TIME_LIMIT")

    async def test_single_call_retry_budget_is_two(self) -> None:
        self.state.answer = lambda record: {
            "status": 429,
            "headers": {"Content-Type": "application/json", "Retry-After": "0"},
            "body": json.dumps({"error": {"code": "SERVER_BUSY", "message": "busy", "details": {}}}),
        }
        with self.assertRaises(ShrinkeeApiError) as caught:
            await self.client.process(b"img")
        self.assertEqual(len(self.state.calls), 3)
        self.assertEqual(caught.exception.code, "SERVER_BUSY")
        self.assertEqual(caught.exception.retry_after, 0)

    async def test_original_kept_header(self) -> None:
        self.state.answer = lambda record: {
            "status": 200,
            "headers": {"Content-Type": "image/png", "X-Shrinkee-Result": "original-kept"},
            "body": b"png-bytes",
        }
        result = await self.client.process(b"png-bytes")
        self.assertTrue(result.original_kept)
        self.assertEqual(result.content_type, "image/png")
        self.assertEqual(result.data, b"png-bytes")


class SyncContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _State()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        port = self.server.server_address[1]
        self.client = ShrinkeeClient("test-key", base_url=f"http://127.0.0.1:{port}", timeout=10)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _form(self, index: int = 0) -> dict[str, Any]:
        call = self.state.calls[index]
        return _parse_multipart(str(call["content_type"]), call["body"])

    def test_blocking_process_resize_and_whoami(self) -> None:
        self.state.answer = lambda record: (
            {
                "status": 200,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps(
                    {
                        "userId": "user_1",
                        "apiKeyId": "key_1",
                        "accountId": "acct_1",
                        "organization": "Kodee",
                        "workspaceId": "ws_1",
                        "workspaceName": "Acme",
                    }
                ),
            }
            if record["method"] == "GET"
            else None
        )
        processed = self.client.process(b"png-bytes", format="webp", quality=80)
        resized = self.client.resize(b"stream-bytes", width=400, resize_mode="fit", format="webp", quality=80)
        identity = self.client.whoami()
        self.assertEqual(processed.data, b"ok-image")
        self.assertEqual(resized.content_type, "image/webp")
        self.assertEqual(self._form(0)["fields"], {"format": "webp", "quality": "80"})
        self.assertEqual(self._form(1)["fields"]["width"], "400")
        self.assertEqual(self._form(1)["fields"]["resize_mode"], "fit")
        self.assertEqual(identity.workspace_name, "Acme")
        self.assertFalse(asyncio.iscoroutine(processed))

    def test_process_many_uses_a_worker_thread_and_stops_on_401(self) -> None:
        def respond(record: dict[str, Any]) -> dict[str, Any]:
            names = [thread.name for thread in threading.enumerate()]
            if "shrinkee" not in names:
                raise AssertionError(names)
            return {
                "status": 401,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"error": {"code": "E_AUTH_INVALID_API_KEY", "message": "rejected", "details": {}}}),
            }

        self.state.answer = respond
        results = list(self.client.process_many([b"one", b"two"], operation="optimize", concurrency=1))
        self.assertEqual(len(self.state.calls), 1)
        self.assertIsNotNone(results[1].error)
        assert results[1].error is not None
        self.assertEqual(results[1].error.code, "ABORTED_AFTER_FATAL")

    def test_process_many_concurrency_cap(self) -> None:
        self.state.delay = 0.3
        results = list(self.client.process_many([b"x"] * 6, concurrency=2))
        self.assertEqual(len(results), 6)
        self.assertTrue(all(item.ok for item in results))
        self.assertLessEqual(self.state.max_inflight, 2)
        self.assertEqual(len(self.state.calls), 6)

    def test_daily_cap_answer_is_not_retried(self) -> None:
        def respond(record: dict[str, Any]) -> dict[str, Any]:
            return {
                "status": 429,
                "headers": {"Content-Type": "application/json", "Retry-After": "40000"},
                "body": json.dumps({"error": {"code": "DAILY_CAP_REACHED", "message": "cap", "details": {}}}),
            }

        self.state.answer = respond
        started = time.time()
        with self.assertRaises(ShrinkeeApiError) as caught:
            self.client.process(b"x")
        self.assertEqual(caught.exception.code, "DAILY_CAP_REACHED")
        self.assertEqual(len(self.state.calls), 1)
        self.assertLess(time.time() - started, 5)

    def _answer_only_the_first_at_once(self) -> None:
        def hold_the_others(record: dict[str, Any]) -> None:
            if record is not self.state.calls[0]:
                time.sleep(3)

        self.state.answer = hold_the_others

    def test_leaving_the_loop_cancels_the_running_requests(self) -> None:
        self._answer_only_the_first_at_once()
        results = self.client.process_many([b"x"] * 3, concurrency=3)
        next(results)
        started = time.time()
        results.close()
        self.assertLess(time.time() - started, 2)
        self.assertNotIn("shrinkee", [thread.name for thread in threading.enumerate()])

    def test_closing_the_async_run_leaves_no_request_running(self) -> None:
        self._answer_only_the_first_at_once()

        async def run() -> int:
            client = AsyncShrinkeeClient("test-key", base_url=self.client._async.base_url)
            results = client.process_many([b"x"] * 3, concurrency=3)
            await results.__anext__()
            await results.aclose()
            return len(asyncio.all_tasks())

        self.assertEqual(asyncio.run(run()), 1)

    def test_a_wrong_value_is_refused_before_the_input_is_read(self) -> None:
        def entries() -> Iterator[bytes]:
            self.fail("the input was read")
            yield b"x"

        with self.assertRaises(ShrinkeeApiError):
            self.client.process_many(entries(), quality=500)

    def test_process_many_stops_when_the_caller_stops(self) -> None:
        pulled = {"count": 0}

        def entries() -> Iterator[bytes]:
            for _ in range(100000):
                pulled["count"] += 1
                yield b"x"

        results = self.client.process_many(entries(), concurrency=2)
        for index, _item in enumerate(results):
            if index >= 5:
                break
        results.close()
        self.assertLess(pulled["count"], 200)
        self.assertLess(len(self.state.calls), 200)


if __name__ == "__main__":
    unittest.main()
