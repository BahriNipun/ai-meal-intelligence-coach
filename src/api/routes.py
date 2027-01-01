from functools import partial
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, File, HTTPException, Query, Request, UploadFile
from openai import OpenAIError
from PIL import Image
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as FormFile

from ai import gateway
from api import schemas
from database.postgres import GlucoseRepository, AnalysisRepository, MealRepository, UserRepository
from helpers.photo import MAX_BYTES, prepare_photo
from models.glucose import Reading
from models.payload import MealLog, SuggestionRequest, User
from services import journal, profiles


def errors(*statuses):
    return {status: {"model": schemas.Error} for status in statuses}


router = APIRouter(prefix="/api", responses=errors("4XX", 400, 413, 500, 503))
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]
glucose = GlucoseRepository()
users = UserRepository()
meals = MealRepository()
analyses = AnalysisRepository()


def gateway_key(
    request: Request,
    key: Annotated[SecretStr | None, Header(alias="X-AI-Gateway-Key",
        description="Optional LiteLLM virtual key, without a Bearer prefix.")] = None,
):
    if key is not None:
        token = key.get_secret_value()
        if (len(request.headers.getlist("X-AI-Gateway-Key")) != 1 or not token.isascii()
                or not token.isprintable() or not token or " " in token or "," in token
                or token.startswith("{{")):
            raise HTTPException(400, "Supply one raw X-AI-Gateway-Key or omit the header.")
    return key


GatewayKey = Annotated[SecretStr | None, Depends(gateway_key)]


def ai_error(exc, message):
    status = getattr(exc, "status_code", None)
    if status in (401, 403):
        return HTTPException(403, "AI gateway rejected the virtual key or model access.")
    if status == 429:
        return HTTPException(429, "AI gateway rate limit reached. Try again later.")
    return HTTPException(503, message)


@router.get("/users", response_model=list[schemas.Profile])
def get_users(request: Request, limit: Limit = 20, offset: Offset = 0,
              include_all: str = Query("false", alias="all", pattern="^[Tt][Rr][Uu][Ee]$|^[Ff][Aa][Ll][Ss][Ee]$")):
    full = include_all.lower() == "true"
    if full and ("limit" in request.query_params or "offset" in request.query_params):
        raise HTTPException(400, "Use all=true alone or all=false with optional limit and offset")
    return profiles.fetch_all_users(users, limit, offset, include_all=full)


@router.post("/users", response_model=schemas.Registration, responses=errors(409))
def create_user(payload: User):
    return profiles.create_user_account(users, payload)


@router.post("/meals", response_model=schemas.Meal, response_model_exclude_unset=True,
             responses=errors(404))
def log_meal(payload: MealLog, key: GatewayKey):
    """Save once. All three statuses represent a persisted meal. Check history before retrying."""
    return journal.process_meal(meals, analyses, partial(gateway.analyze_meal, key=key), payload)


@router.get("/users/{userId}/meals", response_model=schemas.History, response_model_exclude_unset=True)
def list_meals(userId: UUID, limit: Limit = 20, offset: Offset = 0):
    return journal.get_meal_history(meals, str(userId), limit, offset)


@router.get("/users/{userId}/food-patterns", response_model=schemas.Foods)
def food_patterns(userId: UUID):
    return journal.get_food_patterns(meals, str(userId))


@router.post("/users/{userId}/meal-suggestions", response_model=schemas.Suggestion, responses=errors(403, 429, 502))
def suggest(userId: UUID, payload: SuggestionRequest, key: GatewayKey):
    try:
        return journal.suggest_for_profile(meals, partial(gateway.suggest_meal, key=key), str(userId), payload.request)
    except (OpenAIError, httpx.TransportError) as exc:
        raise ai_error(exc, "Meal suggestions are temporarily unavailable. Please retry.") from None
    except ValueError:
        raise HTTPException(502, "The meal service returned an incomplete suggestion. Please try again.")


def check_link(uid, mid):
    if mid and not glucose.meal_belongs_to(uid, mid):
        raise HTTPException(404, "Meal not found for this profile.")


def measurement(row):
    return {"id": row["id"], "mealId": row["meal_id"], "context": row["context"],
            "recordedAt": row["recorded_at"], "value": row["value"], "unit": "mg/dL"}


@router.get("/users/{userId}/glucose-readings", response_model=schemas.Measurements, responses=errors(404))
def readings(userId: UUID, mealId: UUID | None = None, limit: Limit = 20, offset: Offset = 0):
    uid, mid = str(userId), str(mealId) if mealId else None
    check_link(uid, mid)
    rows = glucose.history(uid, mid, limit, offset)
    return {"userId": uid, "readings": [measurement(r) for r in rows[:limit]], "hasMore": len(rows) > limit}


@router.post("/users/{userId}/glucose-readings", status_code=201,
             response_model=schemas.Measurement, responses=errors(404))
def record_reading(userId: UUID, payload: Reading):
    record = payload.to_record(str(userId))
    check_link(record["user_id"], record["meal_id"])
    return measurement(glucose.save(record))


@router.post("/analyze_photo", response_model=schemas.Photo, responses=errors(403, 415, 422, 429, 502))
async def photo(request: Request, key: GatewayKey, file: Annotated[UploadFile, File(description="One still JPEG, PNG or WebP up to 8 MiB")]):
    """Return an editable preview without saving a meal."""
    form = await request.form()
    if sum(isinstance(value, FormFile) for _, value in form.multi_items()) != 1:
        raise HTTPException(400, "Choose one meal photo.")
    raw = await file.read(MAX_BYTES + 1)
    if not raw:
        raise HTTPException(400, "The photo is empty.")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Choose a photo up to 8 MB.")
    try:
        image = await run_in_threadpool(prepare_photo, raw)
    except Image.DecompressionBombError:
        raise HTTPException(413, "Choose a photo up to 25 megapixels.")
    except (OSError, ValueError, SyntaxError):
        raise HTTPException(415, "Choose a valid, still JPEG, PNG or WebP photo.")
    try:
        result = await run_in_threadpool(gateway.analyze_photo, image, key=key)
    except (OpenAIError, httpx.TransportError) as exc:
        raise ai_error(exc, "Photo analysis is unavailable. Try again or enter the meal manually.") from None
    if result is None:
        raise HTTPException(422, "No meal could be identified. Try a clearer photo of the food.")
    if "error" in result:
        raise HTTPException(502, "Could not interpret the photo analysis. Try again.")
    return result
