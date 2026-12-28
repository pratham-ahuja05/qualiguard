"""Operator step: create roles, migrate the schema, add the demo user.

Safe to run repeatedly. An advisory lock stops two copies racing each other.

python -m qualiguard.ops.bootstrap                 migrate to the newest schema
python -m qualiguard.ops.bootstrap downgrade 0002  go back; deletes data the newer schema added
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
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


@contextmanager
def _owner_transaction(settings: BootstrapSettings) -> Iterator[tuple[Connection, Config]]:
    url = settings.owner_database_url.get_secret_value()
    engine = create_engine(
        url.replace("postgresql://", "postgresql+psycopg://", 1),
        poolclass=NullPool,
        hide_parameters=True,
    )
    # One transaction: a failed migration leaves neither roles nor tables behind.
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
        config = Config(str(ALEMBIC_INI))
        config.attributes["connection"] = connection
        yield connection, config


def bootstrap(settings: BootstrapSettings) -> None:
    with _owner_transaction(settings) as (connection, config):
        _ensure_role(connection, "qg_app", settings.app_db_password.get_secret_value())
        _ensure_role(connection, "qg_mcp", settings.mcp_db_password.get_secret_value())
        command.upgrade(config, "head")
        _ensure_demo_user(connection, settings)


def downgrade(settings: BootstrapSettings, revision: str) -> None:
    with _owner_transaction(settings) as (_, config):
        command.downgrade(config, revision)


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
    match sys.argv[1:]:
        case []:
            bootstrap(BootstrapSettings())
            print("Database is migrated and ready.", file=sys.stderr)
        case ["downgrade", revision]:
            downgrade(BootstrapSettings(), revision)
            print(f"Database is back at revision {revision}.", file=sys.stderr)
        case _:
            sys.exit(__doc__)
