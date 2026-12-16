"""Store generation usage and index creator image storage."""

from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_assets_owner_id", "assets", ["owner_id"])
    op.create_table(
        "generation_model_usage",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("generation_jobs.id"), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger()),
        sa.Column("output_tokens", sa.BigInteger()),
        sa.Column("estimated_cost", sa.Numeric(30, 12)),
        sa.Column("currency", sa.String(3)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_model_usage_job_created", "generation_model_usage", ["job_id", "created_at"])


def downgrade():
    op.drop_index("ix_model_usage_job_created", table_name="generation_model_usage")
    op.drop_table("generation_model_usage")
    op.drop_index("ix_assets_owner_id", table_name="assets")
