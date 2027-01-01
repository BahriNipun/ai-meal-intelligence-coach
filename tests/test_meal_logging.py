import json
from unittest.mock import patch
from uuid import uuid4

from openai import OpenAIError

from tests.api_support import DatabaseTest
from api.routes import meals, analyses
from database.errors import StorageError
from database.postgres import query


class MealLoggingTests(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.user = query("INSERT INTO users DEFAULT VALUES RETURNING CAST(id AS text)")[0]
        self.path = f"/api/users/{self.user}"
        self.payload = {"userId": self.user, "mealText": "private-meal", "mealType": "lunch"}
        client = self.enterContext(patch("ai.gateway.gateway_client")).return_value
        self.create = client.chat.completions.with_raw_response.create
        self.create.return_value.status_code = 200
        self.reply = self.create.return_value.parse.return_value
        self.reply.choices[0].finish_reason = "stop"
        self.reply.choices[0].message.content = json.dumps({
            "macros": {"protein": "1", "carbs": "2", "fat": "3"},
            "glycemicImpact": "low", "predictedSpike": "private-estimate",
            "foods": [{"name": "private-meal", "glycemicImpact": "low"}],
            "suggestions": []
        })

    def log(self):
        return self.api.post("/api/meals", json=self.payload)

    def history(self, **params):
        user = params.pop("user", self.user)
        return self.api.get(f"/api/users/{user}/meals", params=params)

    def test_meal_logs_retain_context_without_payload(self):
        previous = meals.save_meal(self.user, "previous", "lunch")
        analyses.generate_insights({"macros": {}, "glycemicImpact": "high"}, previous)
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            response = self.log()
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["patterns"]["avgImpactScore"], 5.5)
        self.assertEqual(result["coaching"]["baseline"]["average"], 9)
        self.assertIn("lower than your previous meal average", result["insights"][0])
        output = str(logs.output)
        self.assertIn(response.headers["X-Correlation-ID"], output)
        self.assertNotIn("private-meal", output)
        self.assertNotIn("private-estimate", output)

    def test_invalid_requests_never_insert(self):
        with patch.object(meals, "save_meal") as save:
            for body in (b"{", b"[]", b'{"userId":"invalid","mealText":"rice"}',
                         json.dumps(dict(self.payload, mealText=" ")).encode()):
                response = self.api.post("/api/meals", content=body, headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 400)
            save.assert_not_called()
        self.create.assert_not_called()

    def test_missing_user(self):
        self.payload["userId"] = str(uuid4())
        self.assertEqual(self.log().status_code, 404)
        self.create.assert_not_called()

    def assert_saved_once(self, result):
        history = self.history().json()["meals"]
        self.assertEqual([row["mealId"] for row in history], [result["mealId"]])

    def test_invalid_analysis_does_not_change_scores(self):
        self.reply.choices[0].message.content = "invalid"
        response = self.log()
        result = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(result["status"], "analysis_unavailable")
        self.assertEqual(result["issue"], "ai_response")
        self.assertIsNone(result["analysis"])
        self.assertIsNone(result["coaching"])
        self.assertEqual(meals.get_food_patterns(self.user), [])
        self.assert_saved_once(result)

    def test_ai_failure_preserves_meal(self):
        self.create.side_effect = OpenAIError("offline")
        result = self.log().json()
        self.assertEqual(result["status"], "analysis_unavailable")
        self.assertEqual(result["issue"], "ai_request")
        self.assert_saved_once(result)

    def test_interrupted_analysis_save_preserves_meal_id(self):
        with patch.object(analyses, "generate_insights", side_effect=StorageError("503")):
            result = self.log().json()
        self.assertEqual(result["status"], "processing_incomplete")
        self.assertEqual(result["issue"], "analysis_storage")
        self.assert_saved_once(result)

    def test_mixed_case_and_numeric_analysis(self):
        message = self.reply.choices[0].message
        data = json.loads(message.content)
        data.update(glycemicImpact=" Low ", predictedSpike=15)
        data["macros"]["protein"] = 20
        message.content = json.dumps(data)
        result = self.log().json()
        self.assertEqual(self.create.call_args.kwargs["response_format"], {"type": "json_object"})
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["analysis"]["glycemicImpact"], "low")
        self.assertEqual(result["analysis"]["macros"]["protein"], "20")

    def test_history_and_food_failures_keep_saved_analysis(self):
        for method, stage in [("get_recent_meals", "meal_history"), ("update_food_patterns", "food_patterns")]:
            with self.subTest(stage=stage), self.assertLogs(level="ERROR"), patch.object(
                meals, method, side_effect=StorageError("503")
            ):
                result = self.log().json()
                self.assertEqual(result["issue"], stage)
                self.assertEqual(result["analysis"]["glycemicImpact"], "low")

    def test_patterns_skip_unknown_and_group_meal_types(self):
        from helpers.pattern_engine import compute_user_patterns
        rows = [{"meal_type": kind, "meal_analysis": [{"glycemic_impact": impact}]}
                for kind, impact in [("Lunch", "high"), ("lunch", "unknown"), ("lunch", "low"),
                                     ("dinner", "high"), ("dinner", "low")]]
        self.assertEqual(compute_user_patterns(rows), {
            "avgImpactScore": 5.5, "recentAvgImpact": 6.67, "highImpactCount": 2,
            "mealTypeImpact": {"lunch": 5.5, "dinner": 5.5}
        })

    def test_history_restores_review_and_filters_by_profile(self):
        meals.save_meal(self.user, "older", "lunch")
        message = self.reply.choices[0].message
        payload = json.loads(message.content)
        payload["macros"].update(calories=420, fiber="6 g")
        payload.pop("glycemicImpact")
        payload["impactScore"] = 7
        payload["foods"] = [{"name": "private-meal", "impactScore": 4}]
        message.content = json.dumps(payload)
        logged = self.log().json()
        self.assertEqual(logged["coaching"]["currentScore"], 7)
        self.assertEqual(logged["coaching"]["scaleMax"], 10)
        self.assertEqual(self.history(user=str(uuid4())).json()["meals"], [])
        response = self.history(limit=1)
        data = response.json()
        self.assertTrue(data["hasMore"])
        self.assertEqual(len(data["meals"]), 1)
        restored = data["meals"][0]
        for key in ("patterns", "insights", "coaching"):
            self.assertEqual(restored[key], logged[key])
        for entry in (logged, restored):
            self.assertEqual(entry["analysis"]["impactScore"], 7)
            self.assertEqual(entry["analysis"]["foods"][0]["impactScore"], 4)
            self.assertEqual(entry["analysis"]["macros"]["calories"], "420")
            self.assertEqual(entry["analysis"]["macros"]["fibre"], "6 g")
        self.assertEqual(restored["analysis"]["foods"], logged["analysis"]["foods"])
        self.create.assert_called_once()

    def test_history_validates_before_lookup(self):
        with patch.object(meals, "get_history") as lookup:
            for params in ({"user":"bad"}, {"offset":"-1"}, {"limit":"0"}, {"limit":"101"}):
                self.assertEqual(self.history(**params).status_code, 400)
            lookup.assert_not_called()

    def test_legacy_meals_and_empty_history(self):
        self.assertEqual(self.history().json(), {"meals": [], "hasMore": False})
        old = meals.save_meal(self.user, "a", None)
        analyses.generate_insights({"macros": {}, "glycemicImpact": "high"}, old)
        meals.save_meal(self.user, "b", None)
        data = self.history().json()
        self.assertFalse(data["hasMore"])
        unscored, scored = data["meals"]
        self.assertIsNone(unscored["analysis"])
        self.assertEqual(scored["analysis"]["glycemicImpact"], "high")
        self.assertIsNone(scored["coaching"])
        self.assertEqual(scored["patterns"]["avgImpactScore"], 9)
        self.create.assert_not_called()

    def test_food_dashboard_filters_invalid_scores_and_sorts(self):
        rows = [dict(food_name="rice", count=1, avg_score=3),
                dict(food_name="apple", count=3, avg_score=1.33),
                dict(food_name="unknown", count=2, avg_score=None)]
        with patch.object(meals, "get_food_patterns", return_value=rows) as lookup:
            result = self.api.get(self.path + "/food-patterns").json()
            lookup.assert_called_once_with(self.user)
        self.assertEqual(result["userId"], self.user)
        self.assertEqual([food["name"] for food in result["foods"]], ["apple", "rice"])
        self.assertEqual(result["foods"][0]["mealCount"], 3)
        self.create.assert_not_called()

    def test_food_dashboard_errors(self):
        with patch.object(meals, "get_food_patterns", side_effect=StorageError("503")) as lookup:
            self.assertEqual(self.api.get("/api/users/invalid/food-patterns").status_code, 400)
            lookup.assert_not_called()
            self.assertEqual(self.api.get(self.path + "/food-patterns").status_code, 503)
