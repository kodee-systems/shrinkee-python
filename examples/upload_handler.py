import os

from flask import Flask, Response, request
from flask.typing import ResponseReturnValue

from shrinkee import ShrinkeeApiError, ShrinkeeClient

client = ShrinkeeClient(os.environ["SHRINKEE_API_KEY"])
app = Flask(__name__)

app.config["MAX_CONTENT_LENGTH"] = 51 * 1024 * 1024  # 50 MiB image plus the form around it


@app.post("/upload")
def upload() -> ResponseReturnValue:
    image = request.files.get("image")
    if image is None:
        return {"error": "Send an image in the field 'image'"}, 400

    try:
        result = client.optimize(image.stream, format="webp")
    except ShrinkeeApiError as error:
        app.logger.error("%s %s: %s", error.status, error.code, error.message)
        status = error.status if error.status in (413, 422) else 502
        return {"error": "The image could not be processed"}, status

    return Response(result.data, mimetype=result.content_type)


if __name__ == "__main__":
    app.run(port=3000)
