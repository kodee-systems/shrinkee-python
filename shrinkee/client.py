"""The asynchronous client. One image per request; ``process_many`` runs many that way."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Awaitable, Iterable
from contextlib import asynccontextmanager

import httpx

from ._version import __version__
from .errors import ShrinkeeApiError
from .files import FileInput, read, too_large
from .limits import MAX_FILE_BYTES
from .many import ManyInput, OnResult, execute_process_many
from .options import idempotency_key as resolve_key
from .options import process_fields, resize_fields
from .responses import is_retryable, retry_delay, to_error, to_result, to_whoami
from .results import FileResult, ImageResult, Whoami

USER_AGENT = f"shrinkee-python/{__version__}"
DEFAULT_BASE_URL = "https://api.shrinkee.com"


class _Secret:
    """Holds the API key so that ``repr`` and ``vars`` never show it."""

    def __init__(self, value: str) -> None:
        self.value = value

    def __repr__(self) -> str:
        return "<hidden>"


class AsyncShrinkeeClient:
    """Async client for ``https://api.shrinkee.com``.

    :class:`shrinkee.ShrinkeeClient` is the same surface with blocking calls.
    Use this class inside an existing event loop.

    ``max_retries`` is the number of extra attempts after the first. When it is
    omitted, a single call retries twice and ``process_many`` retries five times.
    Retries cover HTTP 429, HTTP 503, and network errors, and reuse the same
    ``Idempotency-Key``. A ``Retry-After`` value on 429 or 503 is the delay.

    ``timeout`` limits one attempt as a whole, upload and answer included. It is not applied to an ``http_client``
    of your own, which brings its own settings.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        max_retries: int | None = None,
        timeout: float = 60,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if max_retries is not None and (type(max_retries) is not int or max_retries < 0):
            raise ValueError("max_retries must be an integer >= 0")
        self._api_key = _Secret((api_key or "").strip())
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.max_retries = 2 if max_retries is None else max_retries
        self._many_retries = 5 if max_retries is None else max_retries
        self._http_client = http_client

    async def process(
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

        fields = process_fields(format=format, quality=quality, max_width=max_width, max_height=max_height)
        return await self._single("/v1/process", file, fields, idempotency_key)

    async def optimize(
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

        fields = process_fields(format=format, quality=quality, max_width=max_width, max_height=max_height)
        return await self._single("/v1/optimize", file, fields, idempotency_key)

    async def resize(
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

        fields = resize_fields(width=width, height=height, resize_mode=resize_mode, format=format, quality=quality)
        return await self._single("/v1/resize", file, fields, idempotency_key)

    def process_many(
        self,
        inputs: Iterable[ManyInput] | AsyncIterable[ManyInput],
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
    ) -> AsyncGenerator[FileResult, None]:
        """Optimize or resize many images. One request per image.

        ``operation`` is ``optimize`` (``POST /v1/optimize``) or ``resize``
        (``POST /v1/resize``). Results arrive in completion order. A file larger
        than 50 MiB fails before any request. ``401``, ``402``, ``403`` and
        ``DAILY_CAP_REACHED`` stop scheduling; later inputs are
        ``ABORTED_AFTER_FATAL``.
        """

        if operation == "optimize":
            _refuse(operation, width=width, height=height, resize_mode=resize_mode)
            fields = process_fields(format=format, quality=quality, max_width=max_width, max_height=max_height)
        elif operation == "resize":
            _refuse(operation, max_width=max_width, max_height=max_height)
            fields = resize_fields(width=width, height=height, resize_mode=resize_mode, format=format, quality=quality)
        else:
            raise ValueError("operation must be optimize or resize")

        return self._run_many(inputs, f"/v1/{operation}", fields, concurrency, on_result)

    async def _run_many(
        self,
        inputs: Iterable[ManyInput] | AsyncIterable[ManyInput],
        path: str,
        fields: dict[str, str],
        concurrency: int,
        on_result: OnResult | None,
    ) -> AsyncGenerator[FileResult, None]:
        # One connection pool for the whole run: a client for each image would open a connection for each.
        async with self._session() as http:

            async def send(file: FileInput) -> ImageResult:
                return await self._send(http, path, file, fields, None, self._many_retries, limit_size=True)

            results = execute_process_many(inputs, concurrency=concurrency, send=send, on_result=on_result)
            try:
                async for result in results:
                    yield result
            finally:
                await results.aclose()

    async def whoami(self) -> Whoami:
        """``GET /v1/whoami``. It is not retried."""

        headers = self._headers()
        async with self._session() as http:
            try:
                response = await self._attempt(http.get(f"{self.base_url}/v1/whoami", headers=headers))
            except (httpx.RequestError, asyncio.TimeoutError) as error:
                raise self._network_error(error) from error
        if response.status_code != 200:
            raise to_error(response)
        return to_whoami(response)

    async def _single(
        self, path: str, file: FileInput, fields: dict[str, str], idempotency_key: str | None
    ) -> ImageResult:
        async with self._session() as http:
            return await self._send(http, path, file, fields, idempotency_key, self.max_retries)

    async def _send(
        self,
        http: httpx.AsyncClient,
        path: str,
        file: FileInput,
        fields: dict[str, str],
        idempotency_key: str | None,
        max_retries: int,
        *,
        limit_size: bool = False,
    ) -> ImageResult:
        headers = {**self._headers(), "Idempotency-Key": resolve_key(idempotency_key)}
        # Read once: every retry shares the Idempotency-Key and so must send the same bytes.
        data, filename = await asyncio.to_thread(read, file)
        # A stream of unknown length could not be measured before it was read.
        if limit_size and len(data) > MAX_FILE_BYTES:
            raise too_large(len(data))
        upload = {"file": (filename, data, "application/octet-stream")}
        attempt = 0
        while True:
            try:
                response = await self._attempt(
                    http.post(f"{self.base_url}{path}", headers=headers, files=upload, data=fields)
                )
            except (httpx.RequestError, asyncio.TimeoutError) as error:
                if attempt >= max_retries:
                    raise self._network_error(error) from error
                await asyncio.sleep(retry_delay(None, attempt))
            else:
                if response.status_code == 200:
                    return to_result(response)
                failure = to_error(response)
                if attempt >= max_retries or not is_retryable(failure):
                    raise failure
                await asyncio.sleep(retry_delay(failure.retry_after, attempt))
            attempt += 1

    async def _attempt(self, request: Awaitable[httpx.Response]) -> httpx.Response:
        # httpx limits each read and write, so an answer in small pieces would never reach its limit.
        if self._http_client is not None:
            return await request
        return await asyncio.wait_for(request, self.timeout)

    def _network_error(self, error: Exception) -> ShrinkeeApiError:
        if isinstance(error, asyncio.TimeoutError):
            message = f"No complete answer within {self.timeout} seconds"
        else:
            message = str(error) or "Network request failed"
        return ShrinkeeApiError(message, code="NETWORK_ERROR", status=0)

    def _headers(self) -> dict[str, str]:
        if not self._api_key.value:
            raise ShrinkeeApiError("API key is required", code="MISSING_API_KEY", status=401)
        return {"Authorization": f"Bearer {self._api_key.value}", "User-Agent": USER_AGENT}

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._http_client is not None:
            yield self._http_client
            return
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            yield client


def _refuse(operation: str, **options: int | str | None) -> None:
    """An option of the other operation would otherwise be dropped, and the image billed without it."""

    for name, value in options.items():
        if value is not None:
            raise TypeError(f"{name} is not an option of operation={operation!r}")
