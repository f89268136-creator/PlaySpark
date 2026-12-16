from datetime import datetime, UTC
from uuid import uuid4

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    JSON, Numeric, String, Text, UniqueConstraint, Uuid, text,
)
from sqlalchemy.orm import DeclarativeBase, mapped_column


def now():
    return datetime.now(UTC)


def as_utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    pass


def uuid_id():
    return mapped_column(Uuid, primary_key=True, default=uuid4)


def created_at():
    return mapped_column(DateTime(timezone=True), nullable=False, default=now)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username_normalized", name="uq_users_username_normalized"),)
    id = uuid_id()
    email_normalized = mapped_column(String(320), nullable=False, unique=True)
    password_hash = mapped_column(String(255))
    display_name = mapped_column(String(80), nullable=False)
    username_normalized = mapped_column(String(80))
    created_at = created_at()
    last_login_at = mapped_column(DateTime(timezone=True))
    email_verified_at = mapped_column(DateTime(timezone=True))


class EmailVerification(Base):
    __tablename__ = "email_verifications"
    email_normalized = mapped_column(String(320), primary_key=True)
    code_hash = mapped_column(String(255), nullable=False)
    sent_at = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at = mapped_column(DateTime(timezone=True), nullable=False)
    failed_attempts = mapped_column(Integer, nullable=False)


class Session(Base):
    __tablename__ = "sessions"
    id = uuid_id()
    user_id = mapped_column(ForeignKey("users.id"), nullable=False)
    token_hash = mapped_column(String(64), unique=True, nullable=False)
    created_at = created_at()
    expires_at = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at = mapped_column(DateTime(timezone=True))


class OAuthAccount(Base):
    __tablename__ = "oauth_accounts"
    provider = mapped_column(String(16), primary_key=True)
    provider_user_id = mapped_column(String(64), primary_key=True)
    user_id = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at = created_at()


class OAuthFlow(Base):
    __tablename__ = "oauth_flows"
    state_hash = mapped_column(String(64), primary_key=True)
    browser_hash = mapped_column(String(64), nullable=False)
    provider = mapped_column(String(16), nullable=False)
    return_to = mapped_column(String(256), nullable=False)
    code_verifier = mapped_column(String(128), nullable=False)
    session_id = mapped_column(ForeignKey("sessions.id"))
    expires_at = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at = mapped_column(DateTime(timezone=True))


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (Index("ix_assets_owner_id", "owner_id"),)
    id = uuid_id()
    owner_id = mapped_column(ForeignKey("users.id"), nullable=False)
    object_key = mapped_column(String(512), nullable=False, unique=True)
    content_type = mapped_column(String(64), nullable=False)
    width = mapped_column(Integer, nullable=False)
    height = mapped_column(Integer, nullable=False)
    byte_size = mapped_column(Integer, nullable=False)
    sha256 = mapped_column(String(64), nullable=False)
    created_at = created_at()


class Game(Base):
    __tablename__ = "games"
    __table_args__ = (UniqueConstraint("id", "owner_id"),)
    id = uuid_id()
    owner_id = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at = created_at()
    unpublished_at = mapped_column(DateTime(timezone=True))
    deleted_at = mapped_column(DateTime(timezone=True))


class GenerationJob(Base):
    __tablename__ = "generation_jobs"
    __table_args__ = (
        ForeignKeyConstraint(["game_id", "owner_id"], ["games.id", "games.owner_id"]),
        ForeignKeyConstraint(["cover_asset_id"], ["assets.id"], name="fk_generation_jobs_cover_asset"),
        UniqueConstraint("owner_id", "idempotency_key"),
        UniqueConstraint("id", "game_id", "planned_version_id"),
        CheckConstraint("status IN ('pending','running','succeeded','failed','rejected')"),
        Index("ix_jobs_pending", "created_at", "id", postgresql_where=text("status = 'pending'")),
        Index("ix_jobs_running_lease", "lease_expires_at", postgresql_where=text("status = 'running'")),
        Index("ix_jobs_owner_created", "owner_id", "created_at", "id"),
    )
    id = uuid_id()
    owner_id = mapped_column(ForeignKey("users.id"), nullable=False)
    game_id = mapped_column(Uuid, nullable=False)
    cover_asset_id = mapped_column(Uuid)
    prompt = mapped_column(Text, nullable=False)
    idempotency_key = mapped_column(String(128), nullable=False)
    request_hash = mapped_column(String(64), nullable=False)
    planned_version_id = mapped_column(Uuid, nullable=False, default=uuid4, unique=True)
    status = mapped_column(String(20), nullable=False, default="pending")
    current_stage = mapped_column(String(32), nullable=False, default="queued")
    rework_round = mapped_column(Integer, nullable=False, default=0)
    last_event_seq = mapped_column(Integer, nullable=False, default=0)
    created_at = created_at()
    generation_options = mapped_column(JSON)
    lease_token = mapped_column(Uuid)
    lease_expires_at = mapped_column(DateTime(timezone=True))
    started_at = mapped_column(DateTime(timezone=True))
    finished_at = mapped_column(DateTime(timezone=True))
    error_code = mapped_column(String(64))
    error_message = mapped_column(Text)


class JobAsset(Base):
    __tablename__ = "job_assets"
    __table_args__ = (UniqueConstraint("job_id", "position"),)
    job_id = mapped_column(ForeignKey("generation_jobs.id"), primary_key=True)
    asset_id = mapped_column(ForeignKey("assets.id"), primary_key=True)
    position = mapped_column(Integer, nullable=False)


class JobEvent(Base):
    __tablename__ = "job_events"
    job_id = mapped_column(ForeignKey("generation_jobs.id"), primary_key=True)
    seq = mapped_column(Integer, primary_key=True)
    agent_name = mapped_column(String(64))
    stage = mapped_column(String(32), nullable=False)
    outcome = mapped_column(String(20), nullable=False)
    message = mapped_column(Text, nullable=False)
    occurred_at = created_at()
    rework_round = mapped_column(Integer, nullable=False)
    duration_ms = mapped_column(Integer)
    error_code = mapped_column(String(64))


class ModelUsage(Base):
    __tablename__ = "generation_model_usage"
    __table_args__ = (Index("ix_model_usage_job_created", "job_id", "created_at"),)
    id = uuid_id()
    job_id = mapped_column(ForeignKey("generation_jobs.id"), nullable=False)
    role = mapped_column(String(64), nullable=False)
    model = mapped_column(Text, nullable=False)
    input_tokens = mapped_column(BigInteger)
    output_tokens = mapped_column(BigInteger)
    estimated_cost = mapped_column(Numeric(30, 12))
    currency = mapped_column(String(3))
    created_at = created_at()


class GameVersion(Base):
    __tablename__ = "game_versions"
    __table_args__ = (
        UniqueConstraint("game_id", "id"),
        ForeignKeyConstraint(["job_id", "game_id", "id"],
                             ["generation_jobs.id", "generation_jobs.game_id", "generation_jobs.planned_version_id"]),
        CheckConstraint("(source_type = 'seed' AND job_id IS NULL) OR (source_type = 'generated' AND job_id IS NOT NULL)"),
    )
    id = uuid_id()
    game_id = mapped_column(ForeignKey("games.id"), nullable=False)
    source_type = mapped_column(String(16), nullable=False)
    job_id = mapped_column(Uuid, unique=True)
    title = mapped_column(String(120), nullable=False)
    description = mapped_column(Text, nullable=False)
    tags = mapped_column(JSON, nullable=False)
    instructions = mapped_column(Text, nullable=False)
    cover_path = mapped_column(String(255), nullable=False)
    manifest_key = mapped_column(String(512), nullable=False)
    object_prefix = mapped_column(String(512), nullable=False)
    validated_at = created_at()


class GamePublication(Base):
    __tablename__ = "game_publications"
    __table_args__ = (
        ForeignKeyConstraint(["game_id", "version_id"], ["game_versions.game_id", "game_versions.id"]),
        Index("ix_publications_feed", text("published_at DESC"), "game_id"),
    )
    game_id = mapped_column(ForeignKey("games.id"), primary_key=True)
    version_id = mapped_column(Uuid, nullable=False)
    published_at = created_at()


class GameReaction(Base):
    __tablename__ = "game_reactions"
    __table_args__ = (
        CheckConstraint("kind IN ('like', 'favorite')"),
        Index("ix_game_reactions_user_kind", "user_id", "kind", "game_id"),
    )
    game_id = mapped_column(ForeignKey("games.id"), primary_key=True)
    kind = mapped_column(String(8), primary_key=True)
    user_id = mapped_column(ForeignKey("users.id"), primary_key=True)


class GamePlay(Base):
    __tablename__ = "game_plays"
    __table_args__ = (ForeignKeyConstraint(["game_id", "version_id"], ["game_versions.game_id", "game_versions.id"]),)
    game_id = mapped_column(Uuid, primary_key=True)
    attempt_id = mapped_column(Uuid, primary_key=True)
    version_id = mapped_column(Uuid, nullable=False)
    created_at = created_at()
