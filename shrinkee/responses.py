"""Turning an HTTP response into a result or an error, and timing the retries."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from .errors import ShrinkeeApiError
from .results import ImageResult, Whoami


def retry_after_seconds(raw: str | None) -> float | None:
    """``Retry-After`` as seconds: a number of seconds, or an HTTP date turned into seconds from now."""

    text = (raw or "").strip()
    if not text:
        return None
    if re.fullmatch(r"[0-9]+", text):
        return float(text)
    try:
        date = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if date is None:
        return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())


def is_retryable(error: ShrinkeeApiError) -> bool:
    """Busy is worth another attempt; the daily cap only lifts the next UTC day."""

    return error.status in (429, 503) and error.code != "DAILY_CAP_REACHED"


def retry_delay(retry_after: float | None, attempt: int) -> float:
    return 0.2 * float(2**attempt) if retry_after is None else retry_after


def to_result(response: httpx.Response) -> ImageResult:
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
    return ImageResult(
        data=response.content,
        content_type=content_type or "application/octet-stream",
        request_id=response.headers.get("x-request-id"),
        original_kept=response.headers.get("x-shrinkee-result", "").strip().lower() == "original-kept",
    )


def _json_object(response: httpx.Response) -> dict[str, Any] | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def to_whoami(response: httpx.Response) -> Whoami:
    payload = _json_object(response)
    if payload is None:
        raise ShrinkeeApiError(
            "whoami response was not JSON",
            code="INVALID_RESPONSE",
            status=response.status_code,
            request_id=response.headers.get("x-request-id"),
        )

    def text(name: str) -> str:
        value = payload.get(name)
        return value if isinstance(value, str) else ""

    return Whoami(
        user_id=text("userId"),
        api_key_id=text("apiKeyId"),
        account_id=text("accountId"),
        organization=text("organization"),
        workspace_id=text("workspaceId"),
        workspace_name=text("workspaceName") or text("workspaceId"),
    )


def _unreadable_answer(response: httpx.Response) -> str:
    """The message for an answer that is not the API's own JSON (a proxy or firewall page): its first words."""

    words = " ".join(re.sub(r"<[^>]*>", " ", response.text[:2000]).split())[:120]
    return f"HTTP {response.status_code}: {words}" if words else f"HTTP {response.status_code}"


def to_error(response: httpx.Response) -> ShrinkeeApiError:
    payload = _json_object(response) or {}
    error = payload.get("error")
    if not isinstance(error, dict):
        error = {}
    code, message, details = error.get("code"), error.get("message"), error.get("details")
    return ShrinkeeApiError(
        message if isinstance(message, str) else _unreadable_answer(response),
        code=code if isinstance(code, str) else "HTTP_ERROR",
        status=response.status_code,
        details=details if isinstance(details, dict) else None,
        retry_after=retry_after_seconds(response.headers.get("retry-after")),
        request_id=response.headers.get("x-request-id"),
    )
