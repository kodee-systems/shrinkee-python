"""The one exception of the SDK."""

from __future__ import annotations

from functools import partial
from typing import Any


class ShrinkeeApiError(Exception):
    """One failed call, or one file inside ``process_many``.

    ``code``, ``message``, and ``details`` come from the JSON error envelope.
    ``status`` is the HTTP status (``0`` when the network failed).
    ``retry_after`` is the ``Retry-After`` value in seconds, when the API sent one.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status: int,
        details: dict[str, Any] | None = None,
        retry_after: float | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.details = dict(details or {})
        self.retry_after = retry_after
        self.request_id = request_id

    def __reduce__(self) -> tuple[Any, ...]:
        # The default for exceptions calls the class with the message alone: pickle and copy would fail.
        rebuild = partial(
            type(self),
            code=self.code,
            status=self.status,
            details=self.details,
            retry_after=self.retry_after,
            request_id=self.request_id,
        )
        return rebuild, (self.message,), self.__dict__

    def __str__(self) -> str:
        return self.message


def invalid_request(message: str, code: str = "INVALID_REQUEST") -> ShrinkeeApiError:
    """An input the SDK refuses itself, before any request."""

    return ShrinkeeApiError(message, code=code, status=400, details={"local": True})


def is_fatal(error: ShrinkeeApiError) -> bool:
    """401, 402, 403 and the daily cap fail every further request too."""

    if error.code == "ABORTED_AFTER_FATAL":
        return False
    return error.status in (401, 402, 403) or error.code == "DAILY_CAP_REACHED"
