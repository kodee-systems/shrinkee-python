"""The blocking client. Its calls run on an event loop on a thread of their own."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Generator, Iterable

from .background import LoopThread, run_in_thread
from .client import DEFAULT_BASE_URL, AsyncShrinkeeClient
from .files import FileInput
from .many import ManyInput, OnResult
from .results import FileResult, ImageResult, Whoami


class ShrinkeeClient:
    """Blocking client for ``https://api.shrinkee.com``.

    The calls and their arguments are those of :class:`AsyncShrinkeeClient`.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        max_retries: int | None = None,
        timeout: float = 60,
    ) -> None:
        self._async = AsyncShrinkeeClient(api_key, base_url=base_url, max_retries=max_retries, timeout=timeout)

    def process(
        self,
        file: FileInput,
        *,
        format: str | None = None,
        quality: int | None = None,
        max_width: int | None = None,
        max_height: int | None = None,
        idempotency_key: str | None = None,
    ) -> ImageResult:
        """Optimize or convert one image. ``POST /v1/process``."""

        return run_in_thread(
            self._async.process(
                file,
                format=format,
                quality=quality,
                max_width=max_width,
                max_height=max_height,
                idempotency_key=idempotency_key,
            )
        )

    def optimize(
        self,
        file: FileInput,
        *,
        format: str | None = None,
        quality: int | None = None,
        max_width: int | None = None,
        max_height: int | None = None,
        idempotency_key: str | None = None,
    ) -> ImageResult:
        """Alias of :meth:`process` on ``POST /v1/optimize``."""

        return run_in_thread(
            self._async.optimize(
                file,
                format=format,
                quality=quality,
                max_width=max_width,
                max_height=max_height,
                idempotency_key=idempotency_key,
            )
        )

    def resize(
        self,
        file: FileInput,
        *,
        width: int | None = None,
        height: int | None = None,
        resize_mode: str | None = None,
        format: str | None = None,
        quality: int | None = None,
        idempotency_key: str | None = None,
    ) -> ImageResult:
        """Resize one image. ``POST /v1/resize``. The image is never enlarged."""

        return run_in_thread(
            self._async.resize(
                file,
                width=width,
                height=height,
                resize_mode=resize_mode,
                format=format,
                quality=quality,
                idempotency_key=idempotency_key,
            )
        )

    def whoami(self) -> Whoami:
        """``GET /v1/whoami``. It is not retried."""

        return run_in_thread(self._async.whoami())

    def process_many(
        self,
        inputs: Iterable[ManyInput],
        *,
        operation: str = "optimize",
        concurrency: int = 4,
        on_result: OnResult | None = None,
        format: str | None = None,
        quality: int | None = None,
        max_width: int | None = None,
        max_height: int | None = None,
        width: int | None = None,
        height: int | None = None,
        resize_mode: str | None = None,
    ) -> Generator[FileResult, None, None]:
        """Optimize or resize many images. One request per image.

        No new image starts until the next result is asked for.
        """

        results = self._async.process_many(
            inputs,
            operation=operation,
            concurrency=concurrency,
            on_result=on_result,
            format=format,
            quality=quality,
            max_width=max_width,
            max_height=max_height,
            width=width,
            height=height,
            resize_mode=resize_mode,
        )
        return _iterate(results)


def _iterate(results: AsyncGenerator[FileResult, None]) -> Generator[FileResult, None, None]:
    """One step of the async run for each result the caller asks for."""

    loop = LoopThread()
    try:
        while True:
            result = loop.run(_next(results))
            if result is None:
                return
            yield result
    finally:
        # A caller that stops early (break, close) ends the run: no more input is read and requests are canceled.
        loop.close(results.aclose)


async def _next(results: AsyncGenerator[FileResult, None]) -> FileResult | None:
    try:
        return await results.__anext__()
    except StopAsyncIteration:
        return None
