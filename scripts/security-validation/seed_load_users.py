"""Create synthetic performance accounts only in the dedicated validation DB."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from app.auth.service import AuthService
from app.core.config import get_settings
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

ALLOWED_DATABASE = "vaganexo_security_validation"
ALLOWED_HOST = "127.0.0.1"
ALLOWED_PORT = 15432
EXPECTED_CONTAINER_PORT = 5432


def main() -> None:
    settings = get_settings()
    database_url = settings.database_url
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text("SELECT current_database(), current_user, inet_server_port()")
            ).one()
            if (
                identity[0] != ALLOWED_DATABASE
                or engine.url.host != ALLOWED_HOST
                or engine.url.port != ALLOWED_PORT
                or identity[2] != EXPECTED_CONTAINER_PORT
            ):
                raise RuntimeError(
                    "refusing to seed users outside the dedicated validation database"
                )

        password = os.environ.get("LOAD_TEST_PASSWORD")
        users_file = os.environ.get("LOAD_TEST_USERS_FILE")
        count = int(os.environ.get("LOAD_TEST_USER_COUNT", "5"))
        if not password or not users_file or not 1 <= count <= 10:
            raise RuntimeError(
                "provide a temporary password, users file, and count from 1 to 10"
            )

        credentials = [
            {"email": f"load-{uuid4().hex}@example.test", "password": password}
            for _ in range(count)
        ]
        with Session(engine) as session:
            service = AuthService(session, settings=settings)
            for item in credentials:
                service.create_user(
                    email=item["email"], password=item["password"], verify_email=True
                )

        output = Path(users_file)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(credentials), encoding="utf-8")
        try:
            output.chmod(0o600)
        except OSError:
            pass
        print(
            f"Seeded {len(credentials)} synthetic users in {ALLOWED_DATABASE}; credentials were not printed."
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
