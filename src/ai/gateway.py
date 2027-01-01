import httpx
from openai import OpenAI, OpenAIError
from pydantic import SecretStr

from ai import completions
from api.config import settings, correlation_id

# Pool connections across requests. Credentials belong to each SDK client.
transport = httpx.Client(follow_redirects=False, trust_env=False)


def gateway_client(key: SecretStr | None = None):
    token = settings.gateway_key if key is None else key.get_secret_value()
    if not token:
        raise OpenAIError("AI gateway is not configured")
    return OpenAI(
        api_key=token, base_url=settings.gateway_url, http_client=transport,
        max_retries=0, timeout=60,
        default_headers={"X-Application-Name": "meal-intelligence-coach",
                         "X-Correlation-ID": correlation_id.get()},
    )


def analyze_meal(payload, *, key=None):
    return completions.analyze_meal(gateway_client(key), settings.analysis_model, payload)


def analyze_photo(image, *, key=None):
    if not settings.photo_model.strip():
        raise OpenAIError("Vision is unavailable")
    return completions.analyze_photo(gateway_client(key), settings.photo_model, image)


def suggest_meal(request, meals, foods, *, key=None):
    return completions.suggest_meal(gateway_client(key), settings.suggestion_model, request, meals, foods)
