"""Settings for the PostgreSQL/FastAPI process only."""
import os
from contextvars import ContextVar
from dataclasses import dataclass, field


correlation_id = ContextVar("correlation_id", default="")


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    gateway_url: str
    analysis_model: str
    suggestion_model: str
    photo_model: str
    gateway_audience: str = ""

    @classmethod
    def load(cls):
        return cls(
            os.environ["DATABASE_URL"],
            os.getenv("AI_GATEWAY_BASE_URL", "http://127.0.0.1:4000/v1"),
            os.getenv("AI_MEAL_ANALYSIS_MODEL", "azure-chat"),
            os.getenv("AI_MEAL_SUGGESTION_MODEL", "qwen"),
            os.getenv("AI_PHOTO_MODEL", "azure-chat"),
            os.getenv("AI_GATEWAY_AUDIENCE", "").strip(),
        )


settings = Settings.load()
