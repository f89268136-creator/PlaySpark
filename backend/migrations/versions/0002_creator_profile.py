"""Store creator usernames and recent logins, and index the creator's jobs."""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as users:
        users.add_column(sa.Column("username_normalized", sa.String(80), nullable=True))
        users.add_column(sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
        users.create_unique_constraint("uq_users_username_normalized", ["username_normalized"])
    op.create_index("ix_jobs_owner_created", "generation_jobs", ["owner_id", "created_at", "id"])


def downgrade():
    op.drop_index("ix_jobs_owner_created", table_name="generation_jobs")
    with op.batch_alter_table("users") as users:
        users.drop_constraint("uq_users_username_normalized", type_="unique")
        users.drop_column("last_login_at")
        users.drop_column("username_normalized")
