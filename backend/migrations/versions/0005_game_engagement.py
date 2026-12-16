"""Persist likes, favorites and distinct gameplay attempts."""

from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "game_reactions",
        sa.Column("game_id", sa.Uuid(), sa.ForeignKey("games.id"), primary_key=True),
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.CheckConstraint("kind IN ('like', 'favorite')"),
    )
    op.create_index("ix_game_reactions_user_kind", "game_reactions", ["user_id", "kind", "game_id"])
    op.create_table(
        "game_plays",
        sa.Column("game_id", sa.Uuid(), primary_key=True),
        sa.Column("attempt_id", sa.Uuid(), primary_key=True),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["game_id", "version_id"], ["game_versions.game_id", "game_versions.id"]),
    )


def downgrade():
    op.drop_table("game_plays")
    op.drop_index("ix_game_reactions_user_kind", table_name="game_reactions")
    op.drop_table("game_reactions")
