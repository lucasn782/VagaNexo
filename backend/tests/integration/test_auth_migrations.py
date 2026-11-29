from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL
from tests.conftest import _test_database_url

MIGRATION_DB_NAME = "vaganexo_migration_test"


def _migration_url() -> URL:
    base = _test_database_url()
    assert base.database in {"vaganexo_test", MIGRATION_DB_NAME}
    return base.set(database=MIGRATION_DB_NAME)


def _recreate_disposable_db(url: URL) -> None:
    if url.database != MIGRATION_DB_NAME:
        raise RuntimeError("refusing to recreate a database outside the migration test allowlist")
    admin_url = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(
        admin_url.render_as_string(hide_password=False),
        autocommit=True,
    ) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (url.database,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{url.database}"')
        conn.execute(f'CREATE DATABASE "{url.database}"')


def _drop_disposable_db(url: URL) -> None:
    if url.database != MIGRATION_DB_NAME:
        raise RuntimeError("refusing to drop a database outside the migration test allowlist")
    admin_url = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(
        admin_url.render_as_string(hide_password=False),
        autocommit=True,
    ) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (url.database,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{url.database}"')


def test_auth_migration_preserves_legacy_profiles_and_downgrades_cleanly() -> None:
    url = _migration_url()
    _recreate_disposable_db(url)
    alembic_ini = Path(__file__).resolve().parents[2] / "alembic.ini"
    config = Config(str(alembic_ini))
    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as connection:
        actual_database = connection.execute(text("SELECT current_database()")).scalar_one()
    if actual_database != MIGRATION_DB_NAME:
        engine.dispose()
        raise RuntimeError("refusing migration test because current_database() did not match")

    try:
        # 1. Upgrade to the auth base and insert pre-lifecycle records.
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "d1e2f3a4b5c6")

        legacy_id = uuid.uuid4()
        user_id = uuid.uuid4()
        inactive_user_id = uuid.uuid4()
        suspended_user_id = uuid.uuid4()
        unverified_user_id = uuid.uuid4()
        session_id = uuid.uuid4()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO candidate_profiles (id, full_name) "
                    "VALUES (:id, 'Legacy Candidate')"
                ),
                {"id": legacy_id},
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, is_active) "
                    "VALUES (:id, 'owner@example.com', 'hash', true), "
                    "(:inactive_id, 'disabled@example.com', 'hash', false), "
                    "(:suspended_id, 'suspended@example.com', 'hash', false), "
                    "(:unverified_id, 'unverified@example.com', 'hash', true)"
                ),
                {
                    "id": user_id,
                    "inactive_id": inactive_user_id,
                    "suspended_id": suspended_user_id,
                    "unverified_id": unverified_user_id,
                },
            )
            conn.execute(
                text("UPDATE candidate_profiles SET user_id = :uid WHERE id = :pid"),
                {"uid": user_id, "pid": legacy_id},
            )
            conn.execute(
                text(
                    "INSERT INTO auth_sessions "
                    "(id, user_id, token_hash, csrf_token_hash, expires_at) "
                    "VALUES (:sid, :uid, :th, :ch, now() + interval '1 day')"
                ),
                {"sid": session_id, "uid": user_id, "th": "a" * 64, "ch": "b" * 64},
            )

            # 2. Upgrade through the pre-hardening lifecycle revision and mark
            # previously email-verified accounts, including inactive statuses, for
        # a required credential reset. Unverified active accounts remain exempt.
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "f3a4b5c6d7e8")
            conn.execute(
                text("UPDATE users SET email_verified_at = now() WHERE id = :id"),
                {"id": user_id},
            )
            conn.execute(
                text(
                    "UPDATE users SET email_verified_at = now(), status = 'disabled' WHERE id = :id"
                ),
                {"id": inactive_user_id},
            )
            conn.execute(
                text(
                    "UPDATE users SET email_verified_at = now(), status = 'suspended' "
                    "WHERE id = :id"
                ),
                {"id": suspended_user_id},
            )
            conn.execute(
                text("UPDATE users SET status = 'active' WHERE id = :id"),
                {"id": unverified_user_id},
            )

        with engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "head")

        tables = set(inspect(engine).get_table_names(schema="public"))
        assert {
            "users",
            "auth_sessions",
            "candidate_profiles",
            "account_action_tokens",
            "email_outbox",
        }.issubset(tables)
        with engine.connect() as conn:
            user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
            password_column = next(
                column
                for column in inspect(engine).get_columns("users")
                if column["name"] == "password_hash"
            )
            assert password_column["nullable"] is True
            assert "password_reset_required" in user_columns
            session_columns = {
                column["name"] for column in inspect(engine).get_columns("auth_sessions")
            }
            assert "password_changed_at" in user_columns
            assert {"ip_prefix", "user_agent_summary"}.issubset(session_columns)
            session_indexes = {
                index["name"] for index in inspect(engine).get_indexes("auth_sessions")
            }
            assert "ix_auth_sessions_user_revoked_expires" in session_indexes

        with engine.connect() as conn:
            status_map = dict(conn.execute(text("SELECT email, status FROM users")).fetchall())
            assert status_map == {
                "owner@example.com": "active",
                "disabled@example.com": "disabled",
                "suspended@example.com": "suspended",
                "unverified@example.com": "active",
            }
            assert (
                conn.execute(
                    text("SELECT count(*) FROM users WHERE email_verified_at IS NOT NULL")
                ).scalar_one()
                == 3
            )
            reset_flags = dict(
                conn.execute(text("SELECT email, password_reset_required FROM users")).fetchall()
            )
            assert reset_flags == {
                "owner@example.com": True,
                "disabled@example.com": True,
                "suspended@example.com": True,
                "unverified@example.com": False,
            }
            assert (
                conn.execute(
                    text("SELECT revoked_at IS NOT NULL FROM auth_sessions WHERE id = :id"),
                    {"id": session_id},
                ).scalar_one()
                is True
            )

        pending_id = uuid.uuid4()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, status, is_active) "
                    "VALUES (:id, 'pending@example.com', NULL, 'pending_verification', false)"
                ),
                {"id": pending_id},
            )

        with engine.begin() as conn:
            config.attributes["connection"] = conn
            with pytest.raises(RuntimeError, match="registrations have not set a password"):
                command.downgrade(config, "d1e2f3a4b5c6")

        with engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": pending_id})

        with engine.begin() as conn:
            config.attributes["connection"] = conn
            with pytest.raises(RuntimeError, match="users still need a password reset"):
                command.downgrade(config, "d1e2f3a4b5c6")

        with engine.begin() as conn:
            conn.execute(text("UPDATE users SET password_reset_required = false"))

        # Legacy profile preserved with user_id = NULL
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT full_name, user_id FROM candidate_profiles WHERE id = :id"),
                {"id": legacy_id},
            ).fetchone()
            assert row is not None
            assert row[0] == "Legacy Candidate"
            assert row[1] == user_id

        # 3. Downgrade only the new revision; legacy users, sessions and profiles remain.
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            command.downgrade(config, "d1e2f3a4b5c6")

        tables_after_down = set(inspect(engine).get_table_names(schema="public"))
        assert "users" in tables_after_down
        assert "auth_sessions" in tables_after_down
        assert "account_action_tokens" not in tables_after_down
        assert "email_outbox" not in tables_after_down
        assert "candidate_profiles" in tables_after_down

        with engine.connect() as conn:
            preserved = conn.execute(
                text("SELECT full_name FROM candidate_profiles WHERE id = :id"),
                {"id": legacy_id},
            ).scalar_one()
            assert preserved == "Legacy Candidate"
            assert (
                conn.execute(
                    text("SELECT count(*) FROM auth_sessions WHERE id = :sid"),
                    {"sid": session_id},
                ).scalar_one()
                == 1
            )
            assert (
                conn.execute(
                    text("SELECT count(*) FROM users WHERE id IN (:uid, :inactive_id)"),
                    {"uid": user_id, "inactive_id": inactive_user_id},
                ).scalar_one()
                == 2
            )

        # 4. Re-upgrade maps the same legacy users while preserving existing data.
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "head")

        with engine.connect() as conn:
            assert dict(conn.execute(text("SELECT email, status FROM users")).fetchall()) == {
                "owner@example.com": "active",
                "disabled@example.com": "disabled",
                # The older base schema only preserves is_active, so a
                # suspended account maps to disabled when lifecycle state
                # is reconstructed on re-upgrade.
                "suspended@example.com": "disabled",
                "unverified@example.com": "active",
            }

        # 5. Downgrade the older auth revision and keep the legacy profile.
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            command.downgrade(config, "c8d9e0f1a2b3")
        assert "users" not in set(inspect(engine).get_table_names(schema="public"))
        assert "candidate_profiles" in set(inspect(engine).get_table_names(schema="public"))
    finally:
        engine.dispose()
        _drop_disposable_db(url)
