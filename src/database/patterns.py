from uuid import UUID, uuid5

from helpers.utils import impact_to_score


class FoodPatterns:
    REVIEW_TYPE = "meal_review_v1"

    @staticmethod
    def _ingredient_id(user_id, name, version=2):
        return str(uuid5(UUID(user_id), f"ingredient-v{version}:" + name))

    def _combined_patterns(self, user_id, rows):
        # Keep new totals separate. Convert old sums via the linear midpoint
        # mapping 1 -> 2, 2 -> 5.5, 3 -> 9 before combining counts.
        combined = {}
        for row in rows:
            name = row.get("food_name")
            count = row.get("count")
            total = row.get("total_score")
            if not name or not count or count < 1 or total is None:
                continue
            if row["id"] == self._ingredient_id(user_id, name, 1):
                if not count <= total <= 3 * count:
                    continue
                total = total * 3.5 - count * 1.5
            elif row["id"] != self._ingredient_id(user_id, name):
                continue
            if not count <= total <= 10 * count:
                continue
            previous = combined.get(name, {})
            count += previous.get("count", 0)
            total += previous.get("total_score", 0)
            combined[name] = dict(row, count=count, total_score=total,
                                  avg_score=round(total / count, 2),
                                  last_updated=max(row.get("last_updated") or "",
                                                   previous.get("last_updated") or "") or None)
        return list(combined.values())

    def get_food_patterns(self, user_id):
        return self._combined_patterns(user_id, self._pattern_rows(user_id))

    def update_food_patterns(self, user_id, meal_text, analysis):
        """Return prior ingredient estimates and record each known food once."""
        # Stable IDs separate individual estimates from legacy random-ID meal scores.
        foods = {
            self._ingredient_id(user_id, item["name"]): item
            for item in analysis.get("foods", [])
            if impact_to_score(item) is not None
        }
        if not foods:
            return []
        legacy = [self._ingredient_id(user_id, food["name"], 1) for food in foods.values()]
        rows = self._food_rows(user_id, list(foods) + legacy)
        for key, food in foods.items():
            score = impact_to_score(food)
            self._record_estimate(user_id, key, food["name"], score, rows.get(key))
        return self._combined_patterns(user_id, rows.values())

