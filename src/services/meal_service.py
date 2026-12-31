"""Legacy Functions wiring for the shared journal operations."""
from postgrest.exceptions import APIError
from ai.azureopenai_client import analyze_meal, suggest_meal
from database.analysis_repository import AnalysisRepository
from database.meal_repository import MealRepository
from services import journal

meal_repo = MealRepository()
analysis_repo = AnalysisRepository()


def get_food_patterns(user_id):
    return journal.get_food_patterns(meal_repo, user_id)


def get_meal_history(user_id, limit, offset):
    return journal.get_meal_history(meal_repo, user_id, limit, offset)


def process_meal(request_payload):
    return journal.process_meal(meal_repo, analysis_repo, analyze_meal, APIError, request_payload)


def suggest_for_profile(user_id, request):
    return journal.suggest_for_profile(meal_repo, suggest_meal, user_id, request)
