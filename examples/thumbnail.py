import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

result = client.resize("photo.jpg", width=400, height=400, format="webp")
Path("thumb.webp").write_bytes(result.data)
