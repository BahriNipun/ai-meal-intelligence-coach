from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

import httpx

from tests.api_support import ApiTest
from ai import gateway


class GatewayHeaderTests(ApiTest):
    path = "/api/users/550e8400-e29b-41d4-a716-446655440000/meal-suggestions"

    def setUp(self):
        super().setUp()
        repo = self.enterContext(patch("api.routes.meals"))
        repo.get_history.return_value = []
        repo.get_food_patterns.return_value = []

    def ask(self, headers):
        return self.api.post(self.path, json={"request": "lunch"}, headers=headers)

    def test_parallel_requests_keep_independent_keys_and_correlation_ids(self):
        barrier = Barrier(2, timeout=5)
        seen = {}

        def respond(request):
            cid = request.headers["X-Correlation-ID"]
            if cid != "fallback":
                barrier.wait()
            seen[cid] = request.headers["Authorization"]
            return httpx.Response(429, json={"error": {"message": "limited"}})

        with httpx.Client(transport=httpx.MockTransport(respond)) as client, patch.object(
                gateway, "transport", client), ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.ask, {"X-Correlation-ID": cid, "X-AI-Gateway-Key": "sk-" + cid})
                    for cid in ("one", "two")]
            self.assertEqual([j.result().status_code for j in jobs], [429, 429])
            self.assertEqual(self.ask({"X-Correlation-ID": "fallback"}).status_code, 429)
        self.assertEqual(seen, {"one": "Bearer sk-one", "two": "Bearer sk-two", "fallback": "Bearer test-key"})

    def test_header_works_without_server_credential(self):
        def reject(request):
            self.assertEqual(request.headers["Authorization"], "Bearer sk-user")
            return httpx.Response(403, json={"error": {"message": "sk-user"}})

        with patch.object(gateway, "settings", replace(gateway.settings, gateway_key="")), \
                httpx.Client(transport=httpx.MockTransport(reject)) as client, patch.object(gateway, "transport", client):
            self.assertEqual(self.ask({}).status_code, 503)
            response = self.ask({"X-AI-Gateway-Key": "sk-user"})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("sk-user", response.text)

    def test_invalid_header_does_not_fall_back_to_server_key(self):
        name = "X-AI-Gateway-Key"
        for headers in ({name: ""}, {name: "Bearer sk-a"}, {name: "{{gatewayApiKey}}"},
                        [(name, "sk-one"), (name, "sk-two")]):
            with self.subTest(headers=headers), patch.object(gateway, "gateway_client") as create:
                self.assertEqual(self.ask(headers).status_code, 400)
                create.assert_not_called()

    def test_openapi_exposes_header_only_on_ai_operations(self):
        paths = self.api.get("/openapi.json").json()["paths"]
        endpoints = {(method, path) for path, methods in paths.items() for method, op in methods.items()
                     if any(p["name"] == "X-AI-Gateway-Key" and p["in"] == "header" and not p["required"]
                            for p in op.get("parameters", []))}
        self.assertEqual(endpoints, {("post", "/api/meals"), ("post", "/api/analyze_photo"),
                                     ("post", "/api/users/{userId}/meal-suggestions")})
