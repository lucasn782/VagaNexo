from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text


def test_mfa_upgrade_preserves_existing_rows_and_guards_downgrade(
    isolated_migration_engine: Engine,
) -> None:
    engine = isolated_migration_engine
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    previous, head = "b5c6d7e8f9a0", "c6d7e8f9a0b1"
    uid = uuid4()
    with engine.begin() as db:
        assert db.scalar(text("SELECT current_database()")) == "vaganexo_migration_test"
        config.attributes["connection"] = db
        command.upgrade(config, previous)
        db.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:id, :email, 'hash')"),
            {"id": uid, "email": "mfa-legacy@example.com"},
        )
        db.execute(
            text(
                "INSERT INTO candidate_profiles (id, user_id, full_name) "
                "VALUES (:id, :uid, 'Legacy')"
            ),
            {"id": uuid4(), "uid": uid},
        )
        command.upgrade(config, head)
        assert db.scalar(text("SELECT count(*) FROM users WHERE id = :id"), {"id": uid}) == 1
        assert (
            db.scalar(
                text("SELECT count(*) FROM candidate_profiles WHERE user_id = :id"), {"id": uid}
            )
            == 1
        )
        assert db.scalar(text("SELECT count(*) FROM mfa_credentials")) == 0
        db.execute(
            text(
                "INSERT INTO mfa_credentials "
                "(id, user_id, ciphertext, key_version, last_used_step, enabled_at) "
                "VALUES (:id, :user_id, :ciphertext, 1, 1, now())"
            ),
            {"id": uuid4(), "user_id": uid, "ciphertext": b"fixture"},
        )
    with engine.begin() as db:
        config.attributes["connection"] = db
        with pytest.raises(RuntimeError, match="MFA credentials"), db.begin_nested():
            command.downgrade(config, previous)
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert db.scalar(text("SELECT count(*) FROM mfa_credentials")) == 1
        db.execute(text("DELETE FROM mfa_credentials"))
        command.downgrade(config, previous)
        assert "mfa_credentials" not in inspect(db).get_table_names()
        command.upgrade(config, head)
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert {
            tuple(index["column_names"]) for index in inspect(db).get_indexes("mfa_challenges")
        } == {
            ("credential_id",),
            ("expires_at",),
            ("token_hash",),
        }
