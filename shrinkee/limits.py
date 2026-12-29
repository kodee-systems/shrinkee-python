"""The limits of the API."""

# The largest file the API takes: 50 MiB.
MAX_FILE_BYTES = 50 * 1024 * 1024

# The largest picture in pixels, width times height: 33,554,432.
MAX_PIXELS = 33_554_432

# The longest side in pixels, and the quality the API uses when none is given.
MAX_DIMENSION = 16_384
DEFAULT_QUALITY = 75
