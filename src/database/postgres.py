"""PostgreSQL repositories for the local API. Return JSON-compatible records."""
import json
from api.config import settings

from database.errors import StorageError, EmailAlreadyRegistered
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError, TimeoutError as PoolTimeout

from database.patterns import FoodPatterns

engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)


def query(sql, **params):
    try:
        with engine.begin() as conn:
            return conn.execute(text(sql), params).scalars().all()
    except SQLAlchemyError as exc:
        # Preserve the service layer's existing error contract during cutover.
        state = getattr(getattr(exc, "orig", None), "sqlstate", None)
        unavailable = (
            isinstance(exc, PoolTimeout)
            or (isinstance(exc, OperationalError) and not state)
            or getattr(exc, "connection_invalidated", False)
            or (state or "").startswith("08")
            or state in {"53300", "57P01", "57P02", "57P03"}
        )
        code = "503" if unavailable else state or "database_error"
        raise StorageError(code) from exc


class UserRepository:
    def fetch_user_page(self, limit=20, offset=0):
        return query("""SELECT to_jsonb(u) FROM users u
                        ORDER BY created_at DESC, id DESC LIMIT :n OFFSET :off""",
                     n=limit, off=offset)

    def create_user(self, request_payload):
        rows = query("""INSERT INTO users(email, display_name) VALUES (:email, :name)
                        ON CONFLICT (email) DO NOTHING RETURNING to_jsonb(users)""",
                     email=request_payload.email, name=request_payload.displayName)
        if not rows:
            raise EmailAlreadyRegistered()
        return rows[0]


class GlucoseRepository:
    def meal_belongs_to(self, user_id, meal_id):
        return bool(query("SELECT 1 FROM meals WHERE user_id=:uid AND id=:mid",
                          uid=user_id, mid=meal_id))

    def save(self, record):
        return query("""INSERT INTO glucose_readings(user_id,meal_id,value,context,recorded_at)
                        VALUES (:user_id,:meal_id,:value,:context,:recorded_at)
                        RETURNING to_jsonb(glucose_readings)""", **record)[0]

    def history(self, user_id, meal_id, limit, offset):
        return query("""SELECT to_jsonb(g) FROM glucose_readings g WHERE user_id=:uid
                        AND (CAST(:mid AS uuid) IS NULL OR meal_id=:mid)
                        ORDER BY recorded_at DESC, id DESC LIMIT :n OFFSET :off""",
                     uid=user_id, mid=meal_id, n=limit+1, off=offset)


class AnalysisRepository:
    def generate_insights(self, analysis, meal_id):
        macros = analysis["macros"]
        query("""INSERT INTO meal_analysis(meal_id,protein,carbs,fat,glycemic_impact,
                                           predicted_spike,suggestions)
                 VALUES (:mid,:protein,:carbs,:fat,:impact,:spike,CAST(:suggestions AS jsonb))
                 RETURNING id""", mid=meal_id, protein=macros.get("protein"),
              carbs=macros.get("carbs"), fat=macros.get("fat"),
              impact=str(analysis.get("impactScore") or analysis["glycemicImpact"]),
              spike=analysis.get("predictedSpike"), suggestions=json.dumps(analysis.get("suggestions", [])))


class MealRepository(FoodPatterns):
    def save_meal(self, user_id, meal_text, meal_type):
        return query("""INSERT INTO meals(user_id,meal_text,meal_type)
                        VALUES (:uid,:meal,:kind) RETURNING CAST(id AS text)""",
                     uid=user_id, meal=meal_text, kind=meal_type)[0]

    def save_review(self, user_id, meal_id, review):
        query("""INSERT INTO insights(user_id,meal_id,insight_type,insight_text)
                 VALUES (:uid,:mid,:kind,:review) RETURNING id""",
              uid=user_id, mid=meal_id, kind=self.REVIEW_TYPE, review=json.dumps(review))

    def get_history(self, user_id, offset, limit):
        return query("""
            SELECT to_jsonb(m) || jsonb_build_object(
                'meal_analysis', COALESCE((SELECT jsonb_agg(a ORDER BY a.created_at DESC)
                    FROM meal_analysis a WHERE a.meal_id=m.id), '[]'),
                'insights', COALESCE((SELECT jsonb_agg(i ORDER BY i.created_at DESC)
                    FROM insights i WHERE i.meal_id=m.id AND i.user_id=m.user_id
                    AND i.insight_type=:kind), '[]'))
            FROM meals m WHERE user_id=:uid ORDER BY meal_time DESC,id DESC
            LIMIT :n OFFSET :off""", uid=user_id, kind=self.REVIEW_TYPE, n=limit, off=offset)

    def get_recent_meals(self, user_id, limit=10):
        return self.get_history(user_id, 0, limit)

    def _pattern_rows(self, user_id):
        return query("SELECT to_jsonb(f) FROM food_patterns f WHERE user_id=:uid", uid=user_id)

    def _food_rows(self, user_id, keys):
        rows = query("""SELECT to_jsonb(f) FROM food_patterns f
                        WHERE user_id=:uid AND id=ANY(CAST(:keys AS uuid[]))""",
                     uid=user_id, keys=keys)
        return {row["id"]: row for row in rows}

    def _record_estimate(self, user_id, key, name, score, previous):
        query("""INSERT INTO food_patterns AS f(id,user_id,food_name,count,total_score,avg_score)
                 VALUES (:key,:uid,:name,1,:score,:score)
                 ON CONFLICT (id) DO UPDATE SET count=f.count+1,
                   total_score=f.total_score+excluded.total_score,
                   avg_score=round((f.total_score+excluded.total_score)/(f.count+1),2),
                   last_updated=now()
                 WHERE f.user_id=excluded.user_id RETURNING id""",
              key=key, uid=user_id, name=name, score=score)
