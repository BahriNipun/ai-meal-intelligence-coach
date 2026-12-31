"""Meal Coach ASGI entry point. Run separately from the legacy Functions host."""
import json
import logging
import re
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.config import correlation_id
from api.routes import router
from database.errors import EmailAlreadyRegistered, StorageError
from database.postgres import query
from helpers.photo import MAX_BYTES

app = FastAPI(title="Meal Coach", version="1.0")
logger = logging.getLogger("uvicorn.error")


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    return error(exc.status_code, exc.detail)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Do not echo rejected journal entries or profile information.
    return error(400, "Invalid request. Check the path, query parameters and request body.")


@app.exception_handler(EmailAlreadyRegistered)
async def duplicate_email(request, exc):
    return error(409, "Email already registered")


@app.exception_handler(StorageError)
async def storage_failure(request, exc):
    request.state.storage_code = exc.code
    if exc.code == "23503":
        return error(404, "User not found")
    if exc.code == "503":
        if request.scope["endpoint"].__name__ == "create_user":
            return error(503, "User registration temporarily unavailable")
        return error(503, "Storage temporarily unavailable")
    return error(500, "Storage operation failed")


class BodyLimit:
    """Bound even chunked uploads before multipart parsing."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        limit = MAX_BYTES + 65536
        length = dict(scope["headers"]).get(b"content-length", b"")
        size = 0

        async def limited_receive():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit or (length.isdigit() and int(length) > limit):
                raise HTTPException(413, "Request too large.")
            return message

        await self.app(scope, limited_receive, send)


app.add_middleware(BodyLimit)


@app.middleware("http")
async def request_log(request: Request, call_next):
    supplied = request.headers.get("X-Correlation-ID", "")
    cid = supplied if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", supplied) else str(uuid4())
    token = correlation_id.set(cid)
    start = perf_counter()
    event = {"event": "http_request", "service": "meal-api", "correlation_id": cid,
             "method": request.method}
    try:
        try:
            response = await call_next(request)
        except Exception as exc:
            event["error_type"] = type(exc).__name__
            response = error(500, "Request processing failed")
        response.headers["X-Correlation-ID"] = cid
        response.headers["Cache-Control"] = "private, no-store"
        event.update(status=response.status_code, route=getattr(request.scope.get("route"), "path", "unknown"),
                     duration_ms=round((perf_counter() - start) * 1000, 1))
        if hasattr(request.state, "storage_code"):
            event["storage_code"] = request.state.storage_code
        logger.log(logging.ERROR if response.status_code >= 500 else logging.INFO, json.dumps(event))
        return response
    finally:
        correlation_id.reset(token)


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def ready() -> dict[str, str]:
    try:
        query("SELECT id FROM meals LIMIT 0")
    except StorageError as exc:
        raise StorageError("503") from exc
    return {"status": "ready"}


app.include_router(router)
