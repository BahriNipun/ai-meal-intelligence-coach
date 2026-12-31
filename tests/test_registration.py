from unittest.mock import call, patch

from tests.api_support import ApiTest
from database.errors import EmailAlreadyRegistered, StorageError


class RegistrationTests(ApiTest):
    def setUp(self):
        super().setUp()
        self.db = self.enterContext(patch("api.routes.users"))
        self.email = "private@example.invalid"
        self.profile = {"email": self.email, "display_name": "Test",
                        "id": "550e8400-e29b-41d4-a716-446655440000", "created_at": "2025-01-01"}
        self.db.create_user.return_value = self.profile

    def post(self):
        return self.api.post("/api/users", json={"email": self.email, "displayName": "Test"})

    def test_registration_returns_json_after_single_insert(self):
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"email": self.email, "Result": "User onboarded successfully"})
        self.assertNotIn(self.email, str(logs.output))
        self.db.create_user.assert_called_once()
        self.assertEqual(self.db.create_user.call_args.args[0].displayName, "Test")

    def test_duplicate_email(self):
        self.db.create_user.side_effect = EmailAlreadyRegistered()
        self.assertEqual(self.post().status_code, 409)

    def test_missing_email(self):
        self.assertEqual(self.api.post("/api/users", json={}).status_code, 400)
        self.db.create_user.assert_not_called()

    def test_registration_outage(self):
        self.db.create_user.side_effect = StorageError("503")
        with self.assertLogs("uvicorn.error", level="ERROR") as logs:
            response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "User registration temporarily unavailable"})
        self.assertNotIn(self.email, str(logs.output))

    def test_failed_insert(self):
        self.db.create_user.side_effect = StorageError("internal")
        self.assertEqual(self.post().status_code, 500)

    def test_empty_user_list(self):
        self.db.fetch_user_page.return_value = []
        self.assertEqual(self.api.get("/api/users").json(), [])
        self.db.fetch_user_page.assert_called_once_with(limit=20, offset=0)

    def test_user_page(self):
        self.db.fetch_user_page.return_value = [self.profile]
        self.assertEqual(self.api.get("/api/users?limit=5&offset=10").json(), [self.profile])
        self.db.fetch_user_page.assert_called_once_with(limit=5, offset=10)

    def test_all_users_collects_short_pages(self):
        self.db.fetch_user_page.side_effect = [[self.profile] * 20, [self.profile] * 5, []]
        self.assertEqual(len(self.api.get("/api/users?all=true").json()), 25)
        self.assertEqual(self.db.fetch_user_page.call_args_list, [call(limit=100, offset=i) for i in (0, 20, 25)])

    def test_all_users_empty(self):
        self.db.fetch_user_page.return_value = []
        self.assertEqual(self.api.get("/api/users?all=true").json(), [])

    def test_invalid_all_parameters(self):
        for params in ("all=yes", "all=true&limit=1", "all=true&offset=0"):
            self.assertEqual(self.api.get("/api/users?" + params).status_code, 400)
        self.db.fetch_user_page.assert_not_called()

    def test_invalid_page(self):
        for params in ("limit=0", "limit=101", "offset=-1", "limit=abc"):
            self.assertEqual(self.api.get("/api/users?" + params).status_code, 400)
        self.db.fetch_user_page.assert_not_called()

    def test_lookup_failures(self):
        for code, status in [("503", 503), ("database_error", 500)]:
            self.db.fetch_user_page.side_effect = StorageError(code)
            self.assertEqual(self.api.get("/api/users").status_code, status)
