import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

data = Path("photo.jpg").read_bytes()  # or an open binary file, a BytesIO, ...
result = client.optimize(data, format="webp")

photo, content_type = result.data, result.content_type  # bytes and "image/webp"

print(len(photo), content_type)
