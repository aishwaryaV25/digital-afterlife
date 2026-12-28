"""What people want to happen to their files once they are gone."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plans",
        sa.Column("owner_id", sa.String(length=19), nullable=False),
        sa.Column("silent_days", sa.Integer(), nullable=False),
        sa.Column("grace_days", sa.Integer(), nullable=False),
        sa.Column("needed", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("seen_at", sa.String(length=24), nullable=False),
        sa.Column("counted_at", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=8), nullable=True),
        sa.Column("started_at", sa.String(length=24), nullable=True),
        sa.Column("opens_at", sa.String(length=24), nullable=True),
        sa.Column("stopped_at", sa.String(length=24), nullable=True),
        sa.Column("done_at", sa.String(length=24), nullable=True),
        sa.Column("partly", sa.Boolean(), nullable=False),
        sa.Column("written", sa.Integer(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("run", sa.Integer(), nullable=True),
        sa.Column("missing", sa.Text(), nullable=False),
        sa.CheckConstraint("state IN ('resting', 'started', 'done')", name="known_plan_state"),
        sa.CheckConstraint("reason IN ('silence', 'helpers')", name="known_plan_reason"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("owner_id"),
    )
    op.create_table(
        "helpers",
        sa.Column("owner_id", sa.String(length=19), nullable=False),
        sa.Column("user_id", sa.String(length=19), nullable=False),
        sa.Column("confirmed_at", sa.String(length=24), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["plans.owner_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("owner_id", "user_id"),
    )
    op.create_table(
        "gifts",
        sa.Column("id", sa.String(length=19), nullable=False),
        sa.Column("owner_id", sa.String(length=19), nullable=False),
        sa.Column("user_id", sa.String(length=19), nullable=False),
        sa.Column("asset_id", sa.String(length=19), nullable=True),
        sa.Column("opens_on", sa.String(length=10), nullable=True),
        sa.Column("given_at", sa.String(length=24), nullable=True),
        sa.Column("reached", sa.String(length=19), nullable=True),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["plans.owner_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gifts_owner_id", "gifts", ["owner_id"])
    op.create_index("ix_events_type_asset_seq", "events", ["type", "asset_id", "seq"])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead. Going back could discard history.")
