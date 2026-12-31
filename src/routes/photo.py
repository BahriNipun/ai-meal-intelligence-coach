import json
import logging

import azure.functions as func
import httpx
from openai import OpenAIError
from PIL import Image
from helpers.photo import MAX_BYTES, MAX_PIXELS, prepare_photo

from ai.azureopenai_client import analyze_photo

app = func.Blueprint()


def respond(data, status):
    return func.HttpResponse(json.dumps(data), status_code=status, mimetype="application/json",
                             headers={"Cache-Control": "no-store"})


@app.route(route="analyze_photo", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def upload_meal_photo(req: func.HttpRequest) -> func.HttpResponse:
    if len(req.get_body()) > MAX_BYTES + 65536:
        return respond({"error": "Choose a photo up to 8 MB."}, 413)
    if not req.headers.get("Content-Type", "").lower().startswith("multipart/form-data"):
        return respond({"error": "Upload a photo as multipart form data."}, 400)
    try:
        uploads = list(req.files.items(multi=True))
        try:
            if len(uploads) != 1 or uploads[0][0] != "file":
                return respond({"error": "Choose one meal photo."}, 400)
            raw = uploads[0][1].stream.read(MAX_BYTES + 1)
        finally:
            for _, upload in uploads:
                upload.close()
    except (ValueError, KeyError, TypeError):
        return respond({"error": "Could not read the upload."}, 400)
    if not raw:
        return respond({"error": "The photo is empty."}, 400)
    if len(raw) > MAX_BYTES:
        return respond({"error": "Choose a photo up to 8 MB."}, 413)
    try:
        image = prepare_photo(raw, MAX_PIXELS)
    except Image.DecompressionBombError:
        return respond({"error": "Choose a photo up to 25 megapixels."}, 413)
    except (OSError, ValueError, SyntaxError):
        return respond({"error": "Choose a valid, still JPEG, PNG or WebP photo."}, 415)

    logging.info("Prepared meal photo for analysis (%d bytes)", len(image))
    try:
        result = analyze_photo(image)
    except (OpenAIError, httpx.TransportError) as exc:
        status = getattr(exc, "status_code", None)
        logging.warning("Photo analysis failed (%s, HTTP %s, code=%s)",
                        type(exc).__name__, status, getattr(exc, "code", None))
        if status == 429:
            return respond({"error": "Photo analysis is busy. Please try again later."}, 429)
        return respond({"error": "Photo analysis is unavailable. Try again or enter the meal manually."}, 503)
    if result is None:
        return respond({"error": "No meal could be identified. Try a clearer photo of the food."}, 422)
    if "error" in result:
        logging.warning("Invalid meal photo response (%s)", result["error"])
        return respond({"error": "Could not interpret the photo analysis. Try again."}, 502)
    return respond(result, 200)
