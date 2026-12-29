"""A new version of a file can be stored as what changed since an earlier one."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("objects") as table:
        table.add_column(sa.Column("base_id", sa.String(length=19), nullable=True))
        table.add_column(sa.Column("changes_size", sa.BigInteger(), nullable=True))
        table.create_foreign_key("base_of_changes", "objects", ["base_id"], ["id"])
        table.create_index("ix_objects_base_id", ["base_id"])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead. Going back could discard history.")
