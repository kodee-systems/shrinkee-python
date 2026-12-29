"""Official Shrinkee Python SDK."""

from ._version import __version__
from .client import AsyncShrinkeeClient
from .errors import ShrinkeeApiError
from .limits import DEFAULT_QUALITY, MAX_DIMENSION, MAX_FILE_BYTES, MAX_PIXELS
from .results import FileResult, ImageResult, Whoami
from .sync_client import ShrinkeeClient

__all__ = [
    "DEFAULT_QUALITY",
    "MAX_DIMENSION",
    "MAX_FILE_BYTES",
    "MAX_PIXELS",
    "AsyncShrinkeeClient",
    "FileResult",
    "ImageResult",
    "ShrinkeeApiError",
    "ShrinkeeClient",
    "Whoami",
    "__version__",
]
