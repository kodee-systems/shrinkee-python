import os

from shrinkee import ShrinkeeApiError, ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])

try:
    client.optimize("photo.jpg", format="webp")
except ShrinkeeApiError as error:
    if error.status == 402:
        print("Check the API plan and the card: https://shrinkee.com/dashboard/billing")
    else:
        print(f"{error.status} {error.code}: {error.message} (request {error.request_id})")
