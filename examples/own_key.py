import os

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

client.optimize("photo.jpg", format="webp", idempotency_key="product-1042-main")
