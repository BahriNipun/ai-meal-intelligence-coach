from unittest.mock import patch

from tests.api_support import ApiTest
from database.errors import StorageError


USER = "550e8400-e29b-41d4-a716-446655440000"
MEAL = "550e8400-e29b-41d4-a716-446655440001"
BASE = {"context": "post-meal", "value": 5.5, "unit": "mmol/L",
        "recordedAt": "2025-01-03T11:15:00+01:00", "mealId": MEAL}


class GlucoseTests(ApiTest):
    def setUp(self):
        super().setUp()
        self.db = self.enterContext(patch("api.routes.glucose"))
        self.db.meal_belongs_to.return_value = True
        self.db.save.return_value = {"id": MEAL, "meal_id": MEAL, "value": 99,
                                     "context": "post-meal", "recorded_at": "2025-01-03T10:15:00+00:00"}

    def request(self, method="POST", params=None, user=USER, **changes):
        path = f"/api/users/{user}/glucose-readings"
        if method == "GET":
            return self.api.get(path, params=params)
        return self.api.post(path, json={**BASE, **changes})

    def test_convert_link_and_preserve_time(self):
        response = self.request()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["unit"], "mg/dL")
        self.db.meal_belongs_to.assert_called_once_with(USER, MEAL)
        self.db.save.assert_called_once_with(dict(value=99, user_id=USER, meal_id=MEAL,
            context="post-meal", recorded_at="2025-01-03T10:15:00+00:00"))

    def test_standalone(self):
        self.request(value=88.5, unit="mg/dL", context="fasting", mealId=None)
        self.assertEqual(self.db.save.call_args.args[0]["value"], 88.5)
        self.db.meal_belongs_to.assert_not_called()

    def test_bad_values_never_reach_database(self):
        for changes in ({"value":0}, {"value":-1}, {"value":"NaN"}, {"value":True},
                        {"value":1.234}, {"unit":"mg"}, {"user":"bad"}, {"mealId":"bad"},
                        {"recordedAt":"2025-01-01T10:00"}, {"recordedAt":"2999-01-01T10:00Z"},
                        {"context":"fasting"}, {"context":"something"}, {"userId":USER}):
            with self.subTest(**changes):
                self.assertEqual(self.request(**changes).status_code, 400)
        self.assertFalse(self.db.mock_calls)

    def test_meal_ownership(self):
        self.db.meal_belongs_to.return_value = False
        self.assertEqual(self.request().status_code, 404)
        self.assertEqual(self.request("GET", params={"mealId":MEAL}).status_code, 404)
        self.db.save.assert_not_called()

    def test_history(self):
        self.db.history.return_value = [self.db.save.return_value] * 2
        response = self.request("GET", params={"limit":"1","offset":"3"})
        data = response.json()
        self.assertTrue(data["hasMore"])
        self.assertEqual(len(data["readings"]), 1)
        self.assertEqual(data["userId"], USER)
        self.db.history.assert_called_once_with(USER, None, 1, 3)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_unavailable(self):
        self.db.history.side_effect = StorageError("503")
        with self.assertLogs(level="ERROR"):
            response = self.request("GET")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(b"private",response.content)
