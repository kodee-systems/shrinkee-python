import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

result = client.optimize("IMG_0042.heic", format="jpeg", quality=80)
Path("IMG_0042.jpg").write_bytes(result.data)
