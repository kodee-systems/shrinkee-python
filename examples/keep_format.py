import os
from pathlib import Path

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

result = client.optimize("logo.png")
if result.original_kept:
    print("Already as small as it gets, not billed")
else:
    Path("logo.png").write_bytes(result.data)
