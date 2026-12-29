"""Real-key smoke. Not part of the unit tests.

set SHRINKEE_API_KEY=...
python scripts/smoke.py
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from shrinkee import ImageResult, ShrinkeeClient


def print_image(label: str, result: ImageResult) -> None:
    # Every step asks for a PNG, whose width and height stand at a fixed place.
    width, height = (int.from_bytes(result.data[start : start + 4], "big") for start in (16, 20))
    print(f"{label} {width}x{height} {len(result.data)} bytes {result.content_type}")


def main() -> None:
    client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])
    fixture = Path(__file__).parent.parent / "fixtures" / "sample-400x300.png"
    print(f"whoami workspace={client.whoami().workspace_name}")
    print_image("optimize", client.optimize(fixture, format="png"))
    print_image("resize", client.resize(fixture, width=200, height=150, format="png"))
    with tempfile.TemporaryDirectory() as directory:
        files = [shutil.copy(fixture, os.path.join(directory, name)) for name in ("a.png", "b.png", "c.png")]
        for item in client.process_many(files, format="png"):
            if item.error:
                raise item.error
            assert item.result
            print_image(f"process_many {os.path.basename(item.id)}", item.result)


if __name__ == "__main__":
    main()
