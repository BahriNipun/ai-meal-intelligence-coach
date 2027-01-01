from time import perf_counter
from functools import lru_cache
import os
import ssl
from uuid import UUID

import httpx
from openai import OpenAI, OpenAIError

from ai import completions
from ai.diagnostics import log_gateway
from api.config import settings, correlation_id

# Pool connections across requests. Credentials belong to each SDK client.
transport = httpx.Client(follow_redirects=False, trust_env=False,
                         verify=ssl.create_default_context(cafile=os.getenv("AI_GATEWAY_CA_FILE") or None))


@lru_cache(maxsize=1)
def workload_credential():
    from azure.identity import WorkloadIdentityCredential
    return WorkloadIdentityCredential()


def workload_token():
    start = perf_counter()
    stage = "configuration"
    try:
        audience = UUID(settings.gateway_audience)
        url = httpx.URL(settings.gateway_url)
        if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
            raise ValueError()
        stage = "token_acquisition"
        token = workload_credential().get_token(f"api://{audience}/.default").token
        if not token:
            raise ValueError()
    except Exception as exc:
        log_gateway("gateway_error", start, stage, error=exc)
        raise OpenAIError("Gateway workload identity unavailable") from None
    log_gateway("gateway_token_acquisition", start, stage)
    return token


def gateway_client():
    token = workload_token()
    return OpenAI(
        api_key=token, base_url=settings.gateway_url, http_client=transport,
        max_retries=0, timeout=60,
        default_headers={"X-Application-Name": "meal-intelligence-coach",
                         "X-Correlation-ID": correlation_id.get()},
    )


def analyze_meal(payload):
    return completions.analyze_meal(gateway_client(), settings.analysis_model, payload)


def analyze_photo(image):
    if not settings.photo_model.strip():
        raise OpenAIError("Vision is unavailable")
    return completions.analyze_photo(gateway_client(), settings.photo_model, image)


def suggest_meal(request, meals, foods):
    return completions.suggest_meal(gateway_client(), settings.suggestion_model, request, meals, foods)
