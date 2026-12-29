import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

for width in (400, 800, 1600):
    result = client.resize("photo.jpg", width=width, format="webp")
    Path(f"photo-{width}.webp").write_bytes(result.data)
