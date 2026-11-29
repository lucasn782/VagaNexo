"""Light controlled login/session round trips against an isolated validation stack."""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path

from locust import HttpUser, between, task

users_file = Path(os.environ["LOAD_TEST_USERS_FILE"])
synthetic_users = json.loads(users_file.read_text(encoding="utf-8"))
if not synthetic_users:
    raise RuntimeError("load test requires seeded synthetic users")
_user_cursor = itertools.count()


class LoginRoundTripUser(HttpUser):
    wait_time = between(2, 3)

    def on_start(self) -> None:
        index = next(_user_cursor)
        if os.environ.get("LOAD_SINGLE_ACCOUNT", "false").lower() == "true":
            index = 0
        self.credentials = synthetic_users[index % len(synthetic_users)]

    @task
    def login_me_logout(self) -> None:
        origin = os.environ.get("LOAD_TEST_ORIGIN", "http://127.0.0.1:18030")
        with self.client.post(
            "/api/v1/auth/login",
            json=self.credentials,
            headers={"Origin": origin},
            name="auth.login",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"unexpected login status {response.status_code}")
                return
            try:
                csrf_token = response.json()["csrf_token"]
            except (ValueError, KeyError, TypeError):
                response.failure("login response missing CSRF token")
                return
            response.success()

        with self.client.get(
            "/api/v1/auth/me",
            name="auth.me",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(
                    f"unexpected current-user status {response.status_code}"
                )
                return
            response.success()

        with self.client.post(
            "/api/v1/auth/logout",
            headers={"Origin": origin, "X-CSRF-Token": csrf_token},
            name="auth.logout",
            catch_response=True,
        ) as response:
            if response.status_code != 204:
                response.failure(f"unexpected logout status {response.status_code}")
                return
            response.success()
