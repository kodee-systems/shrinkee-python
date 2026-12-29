"""Checking the options of a call and turning them into form fields."""

from __future__ import annotations

import uuid

from .errors import invalid_request

_FORMATS = ("webp", "avif", "jpeg", "png", "jxl")
_RESIZE_MODES = ("fit", "cover", "contain", "inside", "outside")


def _assert_format(value: str | None) -> None:
    if value is not None and value not in _FORMATS:
        raise invalid_request("format must be webp, avif, jpeg, png or jxl")


def _assert_quality(value: int | None) -> None:
    if value is not None and (type(value) is not int or value < 1 or value > 100):
        raise invalid_request("quality must be an integer from 1 to 100")


def _assert_positive(value: int | None, name: str) -> None:
    if value is not None and (type(value) is not int or value < 1):
        raise invalid_request(f"{name} must be a positive integer")


def _fields(**values: str | int | None) -> dict[str, str]:
    return {name: str(value) for name, value in values.items() if value is not None}


def process_fields(
    *, format: str | None, quality: int | None, max_width: int | None, max_height: int | None
) -> dict[str, str]:
    """The form fields of ``/v1/process`` and ``/v1/optimize``."""

    _assert_format(format)
    _assert_quality(quality)
    _assert_positive(max_width, "max_width")
    _assert_positive(max_height, "max_height")
    return _fields(format=format, quality=quality, max_width=max_width, max_height=max_height)


def resize_fields(
    *, width: int | None, height: int | None, resize_mode: str | None, format: str | None, quality: int | None
) -> dict[str, str]:
    """The form fields of ``/v1/resize``."""

    if width is None and height is None:
        raise invalid_request("resize requires width or height")
    _assert_positive(width, "width")
    _assert_positive(height, "height")
    if resize_mode is not None and resize_mode not in _RESIZE_MODES:
        raise invalid_request("resize_mode must be fit, cover, contain, inside or outside")
    _assert_format(format)
    _assert_quality(quality)
    return _fields(width=width, height=height, resize_mode=resize_mode, format=format, quality=quality)


def idempotency_key(explicit: str | None) -> str:
    if explicit is None:
        return str(uuid.uuid4())
    if not isinstance(explicit, str) or len(explicit) < 8 or len(explicit) > 128:
        raise invalid_request("Idempotency-Key must be 8–128 characters", "INVALID_IDEMPOTENCY_KEY")
    return explicit
