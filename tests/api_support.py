"""FastAPI tests never use the developer's configured gateway or database."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pgserver
import psycopg
from sqlalchemy import create_engine

with patch.dict(os.environ, DATABASE_URL="postgresql+psycopg://localhost:1/test",
                AI_GATEWAY_AUDIENCE="12345678-1111-2222-3333-123456789abc",
                AI_GATEWAY_CA_FILE="", AI_GATEWAY_BASE_URL="https://gateway.invalid/v1",
                AI_MEAL_ANALYSIS_MODEL="azure-chat", AI_MEAL_SUGGESTION_MODEL="qwen",
                AI_PHOTO_MODEL="vision"):
    from main import app


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.api = self.enterContext(TestClient(app))


class DatabaseTest(ApiTest):
    @classmethod
    def setUpClass(cls):
        directory = cls.enterClassContext(tempfile.TemporaryDirectory())
        server = pgserver.get_server(Path(directory) / "data")
        cls.addClassCleanup(server.cleanup)
        schema = Path(__file__).resolve().parents[1] / "database/meal-coach.sql"
        with psycopg.connect(server.get_uri()) as connection:
            connection.execute(schema.read_text(encoding="utf-8"))
        url = server.get_uri().replace("postgresql://", "postgresql+psycopg://")
        cls.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        cls.addClassCleanup(cls.engine.dispose)
        cls.enterClassContext(patch("database.postgres.engine", cls.engine))
