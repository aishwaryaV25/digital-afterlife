"""Runs migrations on the connection that Database.migrate supplies."""

from alembic import context

from afterlife.vault.db import Base

context.configure(
    connection=context.config.attributes["connection"],
    target_metadata=Base.metadata,
    render_as_batch=True,
)
with context.begin_transaction():
    context.run_migrations()
