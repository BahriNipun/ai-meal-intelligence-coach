import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

import httpx

from tests.api_support import ApiTest
from ai import gateway


class GatewayIdentityTests(ApiTest):
    path = "/api/users/550e8400-e29b-41d4-a716-446655440000/meal-suggestions"

    def setUp(self):
        super().setUp()
        repo = self.enterContext(patch("api.routes.meals"))
        repo.get_history.return_value = []
        repo.get_food_patterns.return_value = []

    def ask(self, headers):
        return self.api.post(self.path, json={"request": "lunch"}, headers=headers)

    def test_parallel_requests_keep_independent_correlation_ids(self):
        barrier = Barrier(2, timeout=5)
        seen = {}

        def respond(request):
            cid = request.headers["X-Correlation-ID"]
            barrier.wait()
            seen[cid] = request.headers["Authorization"]
            return httpx.Response(429, json={"error": {"message": "limited"}})

        with httpx.Client(transport=httpx.MockTransport(respond)) as client, patch.object(
                gateway, "transport", client), patch.object(
                gateway, "workload_token", return_value="app-token"), ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.ask, {"X-Correlation-ID": cid})
                    for cid in ("one", "two")]
            self.assertEqual([j.result().status_code for j in jobs], [429, 429])
        self.assertEqual(seen, {"one": "Bearer app-token", "two": "Bearer app-token"})

    def test_missing_audience_skips_token_acquisition(self):
        with patch.object(gateway, "settings", replace(gateway.settings, gateway_audience="")), patch.object(
                gateway, "workload_credential") as cred:
            self.assertEqual(self.ask({}).status_code, 503)
            cred.assert_not_called()

    def test_workload_authentication(self):
        audience = "12345678-1111-2222-3333-123456789abc"
        settings = replace(gateway.settings, gateway_audience=audience, gateway_url="https://gateway.invalid/v1")
        with patch.object(gateway, "settings", settings), patch.object(gateway, "workload_credential") as cred:
            cred.return_value.get_token.return_value.token = "application-token"
            self.assertEqual(gateway.gateway_client().api_key, "application-token")
            cred.return_value.get_token.assert_called_once_with(f"api://{audience}/.default")
            cred.return_value.get_token.side_effect = RuntimeError("unavailable")
            with self.assertRaises(gateway.OpenAIError):
                gateway.gateway_client()
            with patch.object(gateway, "settings", replace(settings, gateway_url="http://gateway.invalid/v1")):
                with self.assertRaises(gateway.OpenAIError):
                    gateway.gateway_client()
            self.assertEqual(cred.return_value.get_token.call_count, 2)

    def test_completion_diagnostics(self):
        def respond(request):
            if failure == "timeout":
                raise httpx.ReadTimeout("private-data", request=request)
            if failure == "http":
                return httpx.Response(503, json={"error": {"message": "private-data"}})
            suggestion = dict(mealType="Lunch", meal="Tofu", preparation="Cook", reason="Fits")
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(suggestion)}}]})

        for failure, status in [("timeout", None), ("http", 503), ("success", 200)]:
            with self.subTest(failure=failure), httpx.Client(transport=httpx.MockTransport(respond)) as client, patch.object(
                    gateway, "transport", client), patch.object(gateway, "workload_credential") as cred, self.assertLogs(
                    "uvicorn.error", level="INFO") as logs:
                cred.return_value.get_token.return_value.token = "private-token"
                response = self.ask({"X-Correlation-ID": "trace-1"})
                self.assertEqual(response.status_code, status or 503)
            events = [json.loads(r.getMessage()) for r in logs.records]
            self.assertEqual(events[0]["event"], "gateway_token_acquisition")
            self.assertEqual(events[1]["event"], "gateway_request" if status == 200 else "gateway_error")
            self.assertEqual(events[1]["status"], status)
            self.assertEqual(events[1]["model"], "qwen")
            self.assertTrue(all(e["correlation_id"] == "trace-1" for e in events))
            if failure == "timeout":
                self.assertEqual(events[1]["cause_type"], "ReadTimeout")
            for secret in ("private-token", "private-data", "lunch"):
                self.assertNotIn(secret, str(logs.output))

    def test_token_failure_is_sanitized(self):
        with patch.object(gateway, "workload_credential") as cred, self.assertLogs("uvicorn.error") as logs:
            cred.return_value.get_token.side_effect = RuntimeError("private-token")
            self.assertEqual(self.ask({}).status_code, 503)
        event = json.loads(logs.records[0].getMessage())
        self.assertEqual(event["stage"], "token_acquisition")
        self.assertEqual(event["error_type"], "RuntimeError")
        self.assertNotIn("private-token", str(logs.output))
