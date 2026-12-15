"""Associate an optional creator-selected cover with a generation job."""

from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("generation_jobs") as jobs:
        jobs.add_column(sa.Column("cover_asset_id", sa.Uuid(), nullable=True))
        jobs.create_foreign_key("fk_generation_jobs_cover_asset", "assets", ["cover_asset_id"], ["id"])


def downgrade():
    with op.batch_alter_table("generation_jobs") as jobs:
        jobs.drop_constraint("fk_generation_jobs_cover_asset", type_="foreignkey")
        jobs.drop_column("cover_asset_id")
