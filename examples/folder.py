import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

files = [path for path in Path("photos").iterdir() if path.is_file()]
Path("optimized").mkdir(exist_ok=True)

for item in client.process_many(files, format="webp", quality=80, concurrency=8):
    if item.result:
        Path("optimized", Path(item.id).stem + ".webp").write_bytes(item.result.data)
    elif item.error:
        print(f"{item.id}: {item.error.code} {item.error.message}")
