"""Track when a game is taken offline or deleted."""

from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("games", sa.Column("unpublished_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("games", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("games", "deleted_at")
    op.drop_column("games", "unpublished_at")
