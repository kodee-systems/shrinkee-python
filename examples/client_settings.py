import os

from shrinkee import ShrinkeeClient

client = ShrinkeeClient(
    os.environ["SHRINKEE_API_KEY"],
    timeout=60,  # seconds for one attempt
    max_retries=2,  # extra attempts; without it process_many uses 5
)

print(client.whoami().workspace_name)
