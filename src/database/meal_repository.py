# log meal to DB without analysis - used when we want to log meal first and analyze later (e.g. with image upload flow)
import datetime
import logging
import json
from database.base_repository import BaseRepository
from database.patterns import FoodPatterns
from postgrest.exceptions import APIError
from database.errors import FoodPatternConflict


class MealRepository(FoodPatterns, BaseRepository):
    def save_review(self, user_id, meal_id, review):
        # Store only the parts of the response absent from meals and meal_analysis.
        self.db.table("insights").insert({
            "user_id": user_id,
            "meal_id": meal_id,
            "insight_type": self.REVIEW_TYPE,
            "insight_text": json.dumps(review),
        }).execute()

    def get_history(self, user_id, offset, limit):
        return (
            self.db.table("meals")
            .select("id,meal_text,meal_type,meal_time,"
                    "meal_analysis(protein,carbs,fat,glycemic_impact,predicted_spike,suggestions,created_at),"
                    "insights(insight_text,created_at)")
            .eq("user_id", user_id)
            .eq("insights.user_id", user_id)
            .eq("insights.insight_type", self.REVIEW_TYPE)
            .order("meal_time", desc=True)
            .order("id", desc=True)
            .range(offset, offset + limit - 1)
            .execute().data
        )

    def get_recent_meals(self, user_id, limit=10):

        res = self.db.table("meals") \
            .select("id, meal_type, meal_time, meal_analysis(*)") \
            .eq("user_id", user_id) \
            .order("meal_time", desc=True) \
            .limit(limit) \
            .execute()

        return res.data if res.data else []


    def _pattern_rows(self, user_id):
        # Walk the ID index so concurrent changes to counts cannot shift page boundaries.
        cursor = None
        while True:
            query = (self.db.table("food_patterns")
                     .select("id,food_name,count,total_score,avg_score,last_updated")
                     .eq("user_id", user_id))
            if cursor:
                query = query.gt("id", cursor)
            rows = query.order("id").limit(250).execute().data
            if not rows:
                break
            yield from rows
            cursor = rows[-1]["id"]

    def _food_rows(self, user_id, keys):
        response = (
            self.db.table("food_patterns")
            .select("id,food_name,count,total_score,avg_score")
            .eq("user_id", user_id)
            .in_("id", keys)
            .execute()
        )
        return {row["id"]: row for row in response.data}

    def _record_estimate(self, user_id, key, name, score, previous):
        # Retry if another request creates or advances this row after our read.
        for attempt in range(3):
            if attempt:
                previous = self._food_rows(user_id, [key]).get(key)
            count = previous["count"] + 1 if previous else 1
            total = previous["total_score"] + score if previous else score
            values = {
                "count": count, "total_score": total, "avg_score": round(total / count, 2),
                "last_updated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
            table = self.db.table("food_patterns")
            if previous:
                saved = (table.update(values).eq("user_id", user_id).eq("id", key)
                         .eq("count", previous["count"]).execute())
                if saved.data:
                    return
            else:
                try:
                    table.insert(dict(values, id=key, user_id=user_id, food_name=name)).execute()
                    return
                except APIError as exc:
                    if exc.code != "23505":
                        raise
        raise FoodPatternConflict(name)

    def log_meal(self, request_payload):
        user_id = str(request_payload.userId)
        meal_text = request_payload.mealText
        meal_type = request_payload.mealType


        meal_insert = self.db.table("meals").insert({
            "user_id": user_id,
            "meal_text": meal_text,
            "meal_type": meal_type,
            "meal_time": datetime.datetime.utcnow().isoformat()
        }).execute()

        if not meal_insert.data:
                raise Exception("Failed to insert meal")



    # Save meal to DB and return AI analysis based on meal text
    def save_meal(self, user_id, meal_text, meal_type) -> str:

        meal_insert = self.db.table("meals").insert({
            "user_id": user_id,
            "meal_text": meal_text,
            "meal_type": meal_type,
            "meal_time": datetime.datetime.utcnow().isoformat()
        }).execute()

        if not meal_insert.data:
                raise Exception("Failed to insert meal")

        meal = meal_insert.data[0]
        meal_id = meal["id"]

        logging.info("Saved meal %s for user %s", meal_id, user_id)

        return meal_id
