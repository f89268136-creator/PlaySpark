"""Track verified addresses and short-lived email codes."""

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    # Existing OAuth-only accounts were created using a verified primary address.
    op.execute(sa.text(
        "UPDATE users SET email_verified_at = created_at WHERE password_hash IS NULL "
        "AND EXISTS (SELECT 1 FROM oauth_accounts WHERE oauth_accounts.user_id = users.id)"
    ))
    op.create_table(
        "email_verifications",
        sa.Column("email_normalized", sa.String(320), primary_key=True),
        sa.Column("code_hash", sa.String(255), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("email_verifications")
    op.drop_column("users", "email_verified_at")
