import json
from concurrent.futures import ThreadPoolExecutor

from tests.api_support import DatabaseTest
from database.postgres import MealRepository, query
from helpers.insight_engine import InsightEngine
from helpers.utils import safe_parse_ai_output


def analyze(text, foods):
    return safe_parse_ai_output(json.dumps({
        "macros": {"protein": "20g", "carbs": "50g", "fat": "10g"},
        "glycemicImpact": "high", "predictedSpike": "unknown", "suggestions": [],
        "foods": foods
    }), text)


class FoodPatternTests(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.repo = MealRepository()
        self.user = self.new_user()
        self.text = "2 cups of brown rice, chicken and brown rice"
        self.analysis = analyze(self.text, [
            {"name": "Brown  Rice", "glycemicImpact": "HIGH"},
            {"name": "chicken", "glycemicImpact": "low"},
            {"name": "brown rice", "glycemicImpact": "high"},
            {"name": "butter", "glycemicImpact": "medium"},
            {"name": "2", "glycemicImpact": "high"},
            {"name": "and", "glycemicImpact": "low"},
            {"name": "chick", "glycemicImpact": "low"},
            {"name": "cups", "glycemicImpact": "high"}, None
        ])

    def record(self):
        return self.repo.update_food_patterns(self.user, self.text, self.analysis)

    def new_user(self):
        return query("INSERT INTO users DEFAULT VALUES RETURNING CAST(id AS text)")[0]

    def rows(self):
        return self.repo.get_food_patterns(self.user)

    def test_dashboard_excludes_legacy_rows(self):
        self.record()
        query("""INSERT INTO food_patterns(user_id, food_name, count, total_score)
                 VALUES (:uid, 'legacy', 1, 4) RETURNING id""", uid=self.user)
        self.assertEqual({r["food_name"] for r in self.rows()}, {"brown rice", "chicken"})

    def test_multiword_foods_have_independent_scores(self):
        self.assertEqual(self.record(), [])
        rows = self.rows()
        self.assertEqual({r["food_name"]: r["total_score"] for r in rows}, {"brown rice": 9, "chicken": 2})
        self.assertTrue(all(r["count"] == 1 for r in rows))

    def test_no_whole_meal_fallback(self):
        for foods in (None, [], "bad", [{"name": "chicken"}],
                      [{"name": "chicken", "glycemicImpact": level} for level in ("low", "high")]):
            self.analysis = analyze(self.text, foods)
            self.assertEqual(self.analysis["glycemicImpact"], "high")
            self.assertEqual(self.record(), [])
        self.assertEqual(self.rows(), [])

    def test_repeat_uses_prior_estimates_and_isolates_users(self):
        self.analysis["foods"] = self.analysis["foods"][:1]
        food = self.analysis["foods"][0]
        food["glycemicImpact"] = "low"
        self.record()
        self.record()
        food["glycemicImpact"] = "high"
        previous = self.record()
        values, = self.rows()
        self.assertEqual((values["count"], values["total_score"], values["avg_score"]), (3, 13, 4.33))
        insights = InsightEngine().generate_personalized_insights(
            self.user, self.text, {}, self.analysis, food_history=previous)
        self.assertIn("brown rice: average estimated impact 2.0/10 across 2 previous meals.", insights)
        self.user = self.new_user()
        self.assertEqual(self.rows(), [])
        self.record()
        self.assertNotEqual(values["id"], self.rows()[0]["id"])

    def test_concurrent_updates_keep_all_estimates(self):
        self.analysis["foods"] = self.analysis["foods"][:1]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: self.record(), range(8)))
        row, = self.rows()
        self.assertEqual((row["count"], row["total_score"]), (8, 72))

    def test_merge_legacy_and_new_estimates_by_count(self):
        rows = [dict(id=self.repo._ingredient_id(self.user, "rice", version),
                     food_name="rice", count=count, total_score=total)
                for version, count, total in [(1, 2, 4), (2, 1, 7)]]
        combined, = self.repo._combined_patterns(self.user, rows)
        self.assertEqual((combined["count"], combined["avg_score"]), (3, 6))

    def test_numeric_meal_and_food_estimates(self):
        for score, label in [(1,"low"), (3,"low"), (4,"medium"), (7,"medium"), (8,"high"), (10,"high")]:
            result = analyze("rice", [{"name":"rice", "impactScore":score}])
            self.assertEqual(result["foods"][0]["glycemicImpact"], label)
            self.assertEqual(result["foods"][0]["impactScore"], score)
        for invalid in [0, 11, 5.5, True]:
            self.assertEqual(analyze("rice", [{"name":"rice","impactScore":invalid}])["foods"], [])
