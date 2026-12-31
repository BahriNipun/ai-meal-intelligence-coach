from database.user_repository import UserRepository
from services import profiles

user_repo = UserRepository()


def fetch_all_users(limit=20, offset=0, *, include_all=False):
    return profiles.fetch_all_users(user_repo, limit, offset, include_all=include_all)


def create_user_account(request_payload):
    return profiles.create_user_account(user_repo, request_payload)
