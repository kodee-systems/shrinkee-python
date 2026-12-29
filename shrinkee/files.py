"""Reading the image a caller hands in: bytes, a path or a binary stream."""

from __future__ import annotations

import os
from typing import IO, Union

from .errors import ShrinkeeApiError, invalid_request
from .limits import MAX_FILE_BYTES

FileInput = Union[bytes, bytearray, memoryview, str, "os.PathLike[str]", IO[bytes]]


def too_large(size: int) -> ShrinkeeApiError:
    return ShrinkeeApiError(
        "File exceeds 50 MiB",
        code="HTTP_LIMIT_EXCEEDED",
        status=413,
        details={"limit_bytes": MAX_FILE_BYTES, "size_bytes": size, "local": True},
    )


def measure(file: FileInput) -> int | None:
    """Byte length without reading a path or a seekable stream. ``None`` when it cannot be told."""

    if isinstance(file, (bytes, bytearray, memoryview)):
        return len(file)
    if isinstance(file, (str, os.PathLike)):
        return os.path.getsize(file)
    try:
        position = file.tell()
        end = file.seek(0, os.SEEK_END)
        file.seek(position)
    except (AttributeError, OSError, ValueError):
        return None
    return end - position


def read(file: FileInput) -> tuple[bytes, str]:
    """The bytes and the file name to send. A missing file raises ``OSError``."""

    data, name = _read_any(file)
    if not data:
        raise invalid_request("file is empty")
    return data, name


def _read_any(file: FileInput) -> tuple[bytes, str]:
    if isinstance(file, (bytes, bytearray, memoryview)):
        return bytes(file), "image"
    if isinstance(file, (str, os.PathLike)):
        with open(file, "rb") as handle:
            return handle.read(), os.path.basename(os.fspath(file)) or "image"
    if not callable(getattr(file, "read", None)):
        raise invalid_request("file must be bytes, a filesystem path, or a binary stream")
    data = file.read()
    if isinstance(data, str):
        raise invalid_request("file stream must be binary")
    name = getattr(file, "name", None)
    if not isinstance(name, (str, bytes, os.PathLike)):
        return bytes(data), "image"
    return bytes(data), os.path.basename(os.fsdecode(name)) or "image"
