from openai import OpenAI, OpenAIError

from ai import completions
from api.config import settings, correlation_id

gateway = OpenAI(
    api_key=settings.gateway_key, base_url=settings.gateway_url,
    max_retries=0, timeout=60,
    default_headers={"X-Application-Name": "meal-intelligence-coach"},
) if settings.gateway_key else None


def gateway_client():
    if gateway is None:
        raise OpenAIError("AI gateway is not configured")
    return gateway.with_options(default_headers={"X-Correlation-ID": correlation_id.get()})


def analyze_meal(payload):
    return completions.analyze_meal(gateway_client(), settings.analysis_model, payload)


def analyze_photo(image):
    return completions.analyze_photo(gateway_client(), settings.photo_model, image)


def suggest_meal(request, meals, foods):
    return completions.suggest_meal(gateway_client(), settings.suggestion_model, request, meals, foods)
