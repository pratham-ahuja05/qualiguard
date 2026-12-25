"""Operator step: create roles, migrate the schema, add the demo user.

Safe to run repeatedly. An advisory lock stops two copies racing each other.
"""

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.pool import NullPool

from qualiguard.config import BootstrapSettings
from qualiguard.services.auth import password_hasher

ALEMBIC_INI = Path("alembic.ini")
LOCK_ID = 7_301_001


def bootstrap(settings: BootstrapSettings) -> None:
    url = settings.owner_database_url.get_secret_value()
    engine = create_engine(
        url.replace("postgresql://", "postgresql+psycopg://", 1),
        poolclass=NullPool,
        hide_parameters=True,
    )
    # One transaction: a failed migration leaves neither roles nor tables behind.
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
        _ensure_role(connection, "qg_app", settings.app_db_password.get_secret_value())
        _ensure_role(connection, "qg_mcp", settings.mcp_db_password.get_secret_value())
        config = Config(str(ALEMBIC_INI))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        _ensure_demo_user(connection, settings)


def _ensure_role(connection: Connection, role: str, password: str) -> None:
    exists = connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role})
    verb = "ALTER" if exists else "CREATE"
    # Role statements cannot take bound parameters, so quote with psycopg's composer.
    statement = sql.SQL(verb + " ROLE {} LOGIN PASSWORD {}").format(
        sql.Identifier(role), sql.Literal(password)
    )
    with connection.connection.cursor() as cursor:
        cursor.execute(statement)


def _ensure_demo_user(connection: Connection, settings: BootstrapSettings) -> None:
    password = settings.demo_password.get_secret_value()
    connection.execute(
        text(
            "INSERT INTO users (username, display_name, password_hash) "
            "VALUES (:username, 'Demo Quality Manager', :hash) "
            "ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash"
        ),
        {"username": settings.demo_username, "hash": password_hasher.hash(password)},
    )


if __name__ == "__main__":
    bootstrap(BootstrapSettings())
    print("Database is migrated and ready.", file=sys.stderr)
