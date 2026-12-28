"""Files are encrypted before they are cut into pieces. Those already here stay as they are."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("objects") as table:
        table.add_column(sa.Column("scope", sa.String(length=19), nullable=False, server_default=""))
        table.add_column(sa.Column("sealed_sha256", sa.String(length=64), nullable=True))
        table.add_column(sa.Column("sealed_size", sa.BigInteger(), nullable=True))
        table.add_column(sa.Column("locked_key", sa.String(length=100), nullable=True))
        table.drop_constraint("one_object_per_policy", type_="unique")
        table.create_unique_constraint("one_object_per_policy", ["sha256", "k", "n", "scope"])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead. Going back could discard history.")
