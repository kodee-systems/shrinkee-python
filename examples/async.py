import asyncio
import os
from pathlib import Path

from shrinkee import AsyncShrinkeeClient


async def main() -> None:
    client = AsyncShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

    result = await client.optimize("photo.jpg", format="webp")
    Path("photo.webp").write_bytes(result.data)

    async for item in client.process_many(["a.jpg", "b.jpg"], format="webp"):
        print(item.id, item.ok)


asyncio.run(main())
