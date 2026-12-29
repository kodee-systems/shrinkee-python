import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

for format in ("webp", "avif"):
    result = client.optimize("photo.jpg", format=format)
    Path(f"photo.{format}").write_bytes(result.data)
