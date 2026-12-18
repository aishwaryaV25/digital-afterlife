"""Attempts to rebuild archived software."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rebuilds",
        sa.Column("id", sa.String(length=19), nullable=False),
        sa.Column("asset_id", sa.String(length=19), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.String(length=19), nullable=False),
        sa.Column("requested_at", sa.String(length=24), nullable=False),
        sa.Column("runner", sa.String(length=8), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.String(length=24), nullable=True),
        sa.Column("finished_at", sa.String(length=24), nullable=True),
        sa.Column("steps", sa.Text(), nullable=False),
        sa.Column("output", sa.Text(), nullable=False),
        sa.Column("log", sa.Text(), nullable=False),
        sa.Column("expected_sha256", sa.String(length=64), nullable=True),
        sa.Column("stdout_sha256", sa.String(length=64), nullable=True),
        sa.Column("python_version", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued', 'running', 'reconstructed', 'partial', 'failed', 'interrupted')",
            name="known_rebuild_state",
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("rebuilds", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_rebuilds_asset_id"), ["asset_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_rebuilds_requested_at"), ["requested_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_rebuilds_state"), ["state"], unique=False)


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead. Going back could discard history.")
