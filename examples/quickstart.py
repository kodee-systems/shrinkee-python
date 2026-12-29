import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

result = client.optimize("photo.jpg", format="webp")
Path("photo.webp").write_bytes(result.data)

before = Path("photo.jpg").stat().st_size
print(f"photo.jpg {before} bytes -> photo.webp {len(result.data)} bytes")
