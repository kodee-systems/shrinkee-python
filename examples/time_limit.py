import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"], timeout=20)  # seconds, one attempt

result = client.optimize("photo.jpg", format="webp")
Path("photo.webp").write_bytes(result.data)
