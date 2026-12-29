"""What the client returns."""

from __future__ import annotations

from dataclasses import dataclass

from .errors import ShrinkeeApiError


@dataclass(frozen=True)
class ImageResult:
    """Image bytes from one successful call."""

    data: bytes
    content_type: str
    request_id: str | None = None
    original_kept: bool = False

    def __repr__(self) -> str:
        # The size, not the bytes: printing a result must not print the picture.
        return (
            f"ImageResult(data=<{len(self.data)} bytes>, content_type={self.content_type!r}, "
            f"request_id={self.request_id!r}, original_kept={self.original_kept!r})"
        )


@dataclass(frozen=True)
class Whoami:
    """``GET /v1/whoami``. ``workspace_name`` is the JSON field ``workspaceName``."""

    user_id: str
    api_key_id: str
    account_id: str
    organization: str
    workspace_id: str
    workspace_name: str


@dataclass(frozen=True)
class FileResult:
    """One file from ``process_many``, in completion order.

    ``result`` is set when ``ok`` is true, ``error`` when it is false.
    """

    id: str
    ok: bool
    result: ImageResult | None = None
    error: ShrinkeeApiError | None = None
