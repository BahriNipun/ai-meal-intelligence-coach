"""Exercise the API against disposable PostgreSQL and a simulated gateway."""
import io
import json
from unittest.mock import patch
from uuid import uuid4

import httpx
from PIL import Image
from sqlalchemy.exc import OperationalError

from tests.api_support import DatabaseTest
from ai import gateway


class PostgresApiTest(DatabaseTest):
    def test_rejected_workload_saves_once_without_exposing_token(self):
        email = str(uuid4()) + "@example.org"
        self.api.post("/api/users", json={"email": email, "displayName": "Synthetic"})
        user = next(r for r in self.api.get("/api/users?all=true").json() if r["email"] == email)
        token = "private-workload-token"
        attempts = []

        def reject(request):
            attempts.append(request.headers["Authorization"])
            return httpx.Response(401, json={"error": {"message": token, "code": token}})

        with httpx.Client(transport=httpx.MockTransport(reject)) as client, patch.object(
                gateway, "transport", client), patch.object(
                gateway, "workload_token", return_value=token), self.assertLogs(level="WARNING") as logs:
            response = self.api.post("/api/meals",
                                     json={"userId": user["id"], "mealText": "beans", "mealType": "lunch"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["issue"], "ai_auth")
        self.assertEqual(attempts, ["Bearer " + token])
        history = self.api.get("/api/users/" + user["id"] + "/meals")
        self.assertEqual([m["mealId"] for m in history.json()["meals"]], [response.json()["mealId"]])
        self.assertNotIn(token, response.text + history.text + str(logs.output))

    def test_journal(self):
        api = self.api
        engine = self.engine
        self.assertEqual(api.get("/health/ready").status_code, 200)
        paths = api.get("/openapi.json").json()["paths"]
        operations = [op for path, methods in paths.items() if path.startswith("/api/")
                      for op in methods.values()]
        self.assertEqual(len(operations), 9)
        self.assertEqual(sum("requestBody" in op for op in operations), 5)
        self.assertNotIn("422", paths["/api/meals"]["post"]["responses"])
        self.assertEqual(api.post("/api/meals", json={}).status_code, 400)
        self.assertEqual(api.get("/api/users?all=true&limit=2").status_code, 400)
        user = {"email": "demo@example.org", "displayName": "Demo"}
        offline = OperationalError(None, None, ConnectionRefusedError())
        with patch.object(engine, "begin", side_effect=offline), self.assertLogs(level="ERROR"):
            self.assertEqual(api.post("/api/users", json=user).status_code, 503)
            self.assertEqual(api.get("/health/ready").status_code, 503)
        self.assertEqual(api.post("/api/users", json=user).status_code, 200)
        self.assertEqual(api.post("/api/users", json=user).status_code, 409)
        uid = api.get("/api/users").json()[0]["id"]
        profile = "/api/users/" + uid
        meal = {"userId": uid, "mealText": "rice", "mealType": "lunch"}
        with patch.object(gateway, "settings", gateway_audience=""):
            self.assertEqual(api.post("/api/meals", json=meal).json()["status"], "analysis_unavailable")
        analysis = {"macros": {"protein": "1", "carbs": "2", "fat": "3"},
                    "glycemicImpact": "low", "predictedSpike": "low", "suggestions": [],
                    "foods": [{"name": "rice", "glycemicImpact": "low"}]}
        received = []

        def respond(request):
            body = json.loads(request.content)
            received.append((request, body))
            output = analysis
            if body["model"] == "qwen":
                output = {"mealType": "Lunch", "meal": "rice", "preparation": "Cook",
                          "reason": "Familiar ingredient"}
            elif body["model"] == "vision":
                output = dict(analysis, mealText="rice")
            return httpx.Response(200, json={"id": "test", "model": body["model"],
                "object": "chat.completion", "created": 1,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": json.dumps(output)}}]})

        transport = self.enterContext(httpx.Client(transport=httpx.MockTransport(respond)))
        headers = {"X-Correlation-ID": "demo-123"}
        with patch.object(gateway, "transport", transport), patch.object(
                gateway, "workload_token", return_value="workload-token"):
            for _ in range(2):
                response = api.post("/api/meals", json=meal, headers=headers)
                self.assertEqual(response.headers["X-Correlation-ID"], "demo-123")
                result = response.json()
                self.assertEqual(result["status"], "completed", result)
            reply = api.post(profile + "/meal-suggestions", json={"request": "lunch"}, headers=headers)
            self.assertEqual(reply.json()["suggestion"]["meal"], "rice")
            photo = io.BytesIO()
            Image.new("RGB", (4, 4)).save(photo, format="PNG")
            preview = api.post("/api/analyze_photo", files={"file": photo.getvalue()}, headers=headers)
            self.assertEqual(preview.json()["mealText"], "rice")
        self.assertEqual([body["model"] for _, body in received], ["azure-chat", "azure-chat", "qwen", "vision"])
        for request, body in received:
            self.assertEqual(str(request.url), "https://gateway.invalid/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer workload-token")
            self.assertNotIn("workload-token", str(body))
            self.assertEqual(request.headers["X-Application-Name"], "meal-intelligence-coach")
            self.assertEqual(request.headers["X-Correlation-ID"], "demo-123")
            self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(api.post("/api/analyze_photo", files={"file": b"invalid"}).status_code, 415)
        self.assertEqual(api.post("/api/analyze_photo", files={"file": b"x" * 8500000}).status_code, 413)
        self.assertEqual(api.post("/api/analyze_photo", files=[("file", b"a"), ("file", b"b")]).status_code, 400)
        chunks = (b"x" * 1000000 for _ in range(9))
        streamed = api.post("/api/meals", content=chunks, headers={"Content-Type": "application/json"})
        self.assertEqual(streamed.status_code, 413)
        history = api.get(profile + "/meals?limit=1").json()
        self.assertTrue(history["hasMore"])
        self.assertEqual(history["meals"][0]["mealId"], result["mealId"])
        self.assertEqual(history["meals"][0]["coaching"], result["coaching"])
        self.assertEqual(api.get(profile + "/food-patterns").json()["foods"][0]["mealCount"], 2)
        readings = profile + "/glucose-readings"
        reading = {"value": 100, "unit": "mg/dL", "context": "post-meal",
                   "mealId": result["mealId"], "recordedAt": "2024-01-01T10:00:00Z"}
        self.assertEqual(api.post(readings, json=reading).status_code, 201)
        self.assertEqual(api.get(readings).json()["readings"][0]["value"], 100)
        self.assertEqual(api.post(profile + "/meal-suggestions", json={}).status_code, 400)
        self.assertEqual(api.post("/api/analyze_photo", files={"file": b""}).status_code, 400)
