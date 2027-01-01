import json
import logging
from time import perf_counter

from api.config import correlation_id

logger = logging.getLogger("uvicorn.error")


def log_gateway(event, start, stage, *, error=None, **fields):
    # Only emit explicit metadata. SDK messages can include request or response data.
    if error is not None:
        fields["error_type"] = type(error).__name__
        if error.__cause__ is not None:
            fields["cause_type"] = type(error.__cause__).__name__
    logger.log(logging.ERROR if error is not None else logging.INFO, json.dumps({
        "event": event, "service": "meal-api", "correlation_id": correlation_id.get(),
        "stage": stage, "duration_ms": round((perf_counter() - start) * 1000, 1), **fields,
    }))


def create_completion(completions, *, model, **kwargs):
    start = perf_counter()
    status = None
    try:
        raw = completions.with_raw_response.create(model=model, **kwargs)
        status = raw.status_code
        result = raw.parse()
    except Exception as exc:
        log_gateway("gateway_error", start, "completion", model=model,
                    status=getattr(exc, "status_code", status), error=exc)
        raise
    log_gateway("gateway_request", start, "completion", model=model, status=status)
    return result
