"""Alembic entry point. The caller (ops.bootstrap) supplies the owner connection."""

from alembic import context

from qualiguard.models import Base

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("Run migrations with: python -m qualiguard.ops.bootstrap")

context.configure(connection=connection, target_metadata=Base.metadata)
with context.begin_transaction():
    context.run_migrations()
