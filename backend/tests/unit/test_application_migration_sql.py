"""Offline PostgreSQL DDL generation; no database connection or migration."""

import importlib.util
from io import StringIO
from pathlib import Path
from typing import Any

from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_tracker_migration_generates_postgresql_upgrade_and_downgrade() -> None:
    path = (
        Path(__file__).resolve().parents[2] / "alembic/versions/d7e8f9a0b1c2_application_tracker.py"
    )
    spec = importlib.util.spec_from_file_location("tracker_migration", path)
    assert spec is not None and spec.loader is not None
    migration: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "c6d7e8f9a0b1"
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    sql = output.getvalue()
    for expected in (
        "CREATE TABLE applications",
        "CREATE TABLE application_transitions",
        "FOREIGN KEY(owner_id) REFERENCES users",
        "FOREIGN KEY(application_id) REFERENCES applications",
        "CREATE UNIQUE INDEX ix_application_transitions_application_sequence",
        "DROP TABLE application_transitions",
        "DROP TABLE applications",
    ):
        assert expected in sql
