"""Copies promised to work in progress, and a memory of what has been deleted."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reservations",
        sa.Column("job", sa.String(length=19), nullable=False),
        sa.Column("node", sa.String(length=63), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("object_id", sa.String(length=19), nullable=False),
        sa.PrimaryKeyConstraint("job", "node", "sha256"),
    )
    op.create_index("ix_reservations_object_id", "reservations", ["object_id"])
    op.create_index("reservations_by_copy", "reservations", ["node", "sha256"])
    # Everything in the queue so far is still to be done. Until now, finished requests were forgotten.
    op.add_column("deletions", sa.Column("done_at", sa.String(length=24), nullable=True))
    op.create_index("ix_deletions_done_at", "deletions", ["done_at"])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead. Going back could discard history.")
