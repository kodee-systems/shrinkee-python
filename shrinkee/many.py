"""Many images, one request each, with a bounded number in flight."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable, Iterable
from typing import Any, Union

from .errors import ShrinkeeApiError, invalid_request, is_fatal
from .files import FileInput, measure, too_large
from .limits import MAX_FILE_BYTES
from .results import FileResult, ImageResult

ManyInput = Union[FileInput, "tuple[str, FileInput]", "dict[str, Any]"]
"""A file, or a file with the caller's own id as ``(id, file)`` or ``{"id": id, "file": file}``."""

OnResult = Callable[[FileResult], Union[None, Awaitable[None]]]
Send = Callable[[FileInput], Awaitable[ImageResult]]


def _with_id(item: Any, index: int) -> tuple[str, FileInput]:
    if isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str):
        return item[0], item[1]
    if isinstance(item, dict) and isinstance(item.get("id"), str) and "file" in item:
        return item["id"], item["file"]
    if isinstance(item, (str, os.PathLike)):
        return os.fspath(item), item
    return str(index), item


async def _as_async(inputs: Iterable[ManyInput] | AsyncIterable[ManyInput]) -> AsyncGenerator[ManyInput, None]:
    if isinstance(inputs, AsyncIterable):
        async for item in inputs:
            yield item
    else:
        for item in inputs:
            yield item


def _skipped(item: ManyInput, index: int, fatal: ShrinkeeApiError) -> FileResult:
    error = ShrinkeeApiError(
        "Stopped after a fatal error",
        code="ABORTED_AFTER_FATAL",
        status=fatal.status,
        details={
            "code": fatal.code,
            "message": fatal.message,
            "status": fatal.status,
            "details": fatal.details,
            "requestId": fatal.request_id,
        },
    )
    return FileResult(_with_id(item, index)[0], ok=False, error=error)


async def _send_one(item: ManyInput, index: int, send: Send) -> FileResult:
    file_id, file = _with_id(item, index)
    try:
        size = await asyncio.to_thread(measure, file)
        if size is not None and size > MAX_FILE_BYTES:
            raise too_large(size)
        return FileResult(file_id, ok=True, result=await send(file))
    except ShrinkeeApiError as error:
        return FileResult(file_id, ok=False, error=error)
    except OSError as error:
        return FileResult(file_id, ok=False, error=invalid_request(f"Cannot read {file_id}: {error}"))
    except Exception as error:
        failure = ShrinkeeApiError(str(error) or "Image processing failed", code="PROCESSING_FAILED", status=0)
        return FileResult(file_id, ok=False, error=failure)


class _Run:
    """What the tasks of one run share: the callback, and why no further file may start."""

    def __init__(self, on_result: OnResult | None) -> None:
        self._on_result = on_result
        self.fatal: ShrinkeeApiError | None = None
        self.callback_error: Exception | None = None

    async def report(self, result: FileResult) -> FileResult:
        if self._on_result is not None:
            try:
                returned = self._on_result(result)
                if returned is not None:
                    await returned
            except Exception as error:
                self.callback_error = error
        return result

    async def send(self, item: ManyInput, index: int, send: Send) -> FileResult:
        result = await _send_one(item, index, send)
        if result.error is not None and is_fatal(result.error):
            self.fatal = self.fatal or result.error
        return await self.report(result)

    @property
    def stopped(self) -> bool:
        return self.fatal is not None or self.callback_error is not None


async def execute_process_many(
    inputs: Iterable[ManyInput] | AsyncIterable[ManyInput],
    *,
    concurrency: int,
    send: Send,
    on_result: OnResult | None = None,
) -> AsyncGenerator[FileResult, None]:
    """Yield one ``FileResult`` per input, in completion order.

    The input is pulled only to fill free slots. ``401``, ``402``, ``403`` and
    ``DAILY_CAP_REACHED`` stop scheduling. Later inputs are ``ABORTED_AFTER_FATAL``.
    """

    if type(concurrency) is not int or concurrency < 1 or concurrency > 16:
        raise ValueError("concurrency must be an integer from 1 to 16")

    run = _Run(on_result)
    items = _as_async(inputs)
    in_flight: set[asyncio.Task[FileResult]] = set()
    index = 0
    exhausted = False
    try:
        while True:
            while not exhausted and not run.stopped and len(in_flight) < concurrency:
                try:
                    item = await items.__anext__()
                except StopAsyncIteration:
                    exhausted = True
                    break
                # A fatal answer or a failed callback may have arrived while this input was being read.
                if run.fatal is not None:
                    yield await run.report(_skipped(item, index, run.fatal))
                elif run.callback_error is None:
                    in_flight.add(asyncio.create_task(run.send(item, index, send)))
                index += 1
            if not in_flight:
                break
            done, in_flight = await asyncio.wait(in_flight, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                yield task.result()

        if run.callback_error is None and run.fatal is not None:
            async for item in items:
                yield await run.report(_skipped(item, index, run.fatal))
                index += 1
        if run.callback_error is not None:
            raise run.callback_error
    finally:
        await items.aclose()
        for task in in_flight:
            task.cancel()
        # The run ends only when its requests have ended.
        await asyncio.gather(*in_flight, return_exceptions=True)
