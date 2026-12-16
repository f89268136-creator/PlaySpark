from datetime import datetime
from hashlib import sha256
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID, uuid4
import json

from fastapi import APIRouter, Depends, Header, Request, Response, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.auth import Creator, Db
from app.api.common import ApiError, check_origin, missing
from app.core.logging import log
from app.db.events import append_event, finish_job
from app.db.models import Asset, Game, GamePublication, GameVersion, GenerationJob, JobAsset, JobEvent, as_utc, now
from app.db.usage import (
    CreatorUsage, Quota, UsageSummary, daily_window, image_storage_bytes, lock_creator_quota,
    submitted_jobs, summarize_model_usage,
)
from app.runtime.manifest import Manifest
from app.runtime.tickets import issue
from app.storage.oss import ObjectMissing


router = APIRouter(prefix="/api/v1/create", tags=["Create"])
write = [Depends(check_origin)]
Status = Literal["pending", "running", "succeeded", "failed", "rejected"]


class ImageResult(BaseModel):
    assetId: UUID
    contentType: str
    width: int
    height: int


class JobRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    imageAssetIds: list[UUID] = Field(default_factory=list, max_length=6)
    coverAssetId: UUID | None = None

    @field_validator("prompt")
    @classmethod
    def strip_prompt(cls, value):
        if not value.strip():
            raise ValueError("Empty prompt")
        return value.strip()

    @field_validator("imageAssetIds")
    @classmethod
    def unique_assets(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Duplicate assets")
        return value


class JobAccepted(BaseModel):
    jobId: UUID
    status: Status


class CreatorGame(JobAccepted):
    gameId: UUID
    title: str
    createdAt: datetime
    published: bool
    offline: bool


class CreatorGames(BaseModel):
    items: list[CreatorGame]


class GameResult(BaseModel):
    gameId: UUID
    versionId: UUID


class JobFailure(BaseModel):
    code: str
    message: str
    stage: str


class EventResult(BaseModel):
    seq: int
    agentName: str | None
    stage: str
    outcome: str
    message: str
    occurredAt: datetime
    reworkRound: int
    durationMs: int | None
    errorCode: str | None


class JobSnapshot(JobAccepted):
    currentStage: str
    events: list[EventResult]
    result: GameResult | None
    failure: JobFailure | None
    modelUsage: UsageSummary


class PreviewResult(BaseModel):
    entryUrl: str
    expiresAt: datetime
    instructions: str


class PublicationRequest(BaseModel):
    versionId: UUID


class PublicationResult(GameResult):
    publishedAt: datetime


@router.get("/usage", response_model=CreatorUsage)
def usage(request: Request, owner: Creator, db: Db):
    settings = request.app.state.settings
    start, end = daily_window()
    return CreatorUsage(
        dailyJobs=Quota(used=submitted_jobs(db, owner, start, end), limit=settings.creator_daily_job_limit),
        storageBytes=Quota(used=image_storage_bytes(db, owner), limit=settings.creator_storage_limit_bytes),
        resetsAt=end,
        modelUsage=summarize_model_usage(db, creator_id=owner, start=start, end=end),
    )


@router.post("/assets/images", status_code=201, response_model=ImageResult, dependencies=write)
def upload(file: UploadFile, request: Request, owner: Creator, db: Db):
    data = file.file.read(8_000_001)
    if len(data) > 8_000_000:
        raise ApiError(413, "IMAGE_TOO_LARGE", "图片超过 8 MB")
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 16_000_000:
                raise ApiError(413, "IMAGE_TOO_LARGE", "图片像素过多")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            width, height = image.size
            clean = BytesIO()
            image.save(clean, format="PNG")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ApiError(415, "UNSUPPORTED_IMAGE", "请选择可读取的 PNG、JPEG 或 WebP") from None
    data = clean.getvalue()
    if len(data) > 12_000_000:
        raise ApiError(413, "IMAGE_TOO_LARGE", "转换后的图片过大")
    lock_creator_quota(db, owner)
    if image_storage_bytes(db, owner) + len(data) > request.app.state.settings.creator_storage_limit_bytes:
        raise ApiError(409, "STORAGE_QUOTA_EXCEEDED", "图片存储空间不足，无法上传这张图片")
    asset_id = uuid4()
    key = f"uploads/{owner}/{asset_id}/source"
    request.app.state.storage.put(key, data, "image/png")
    db.add(Asset(id=asset_id, owner_id=owner, object_key=key, content_type="image/png",
                 width=width, height=height, byte_size=len(data), sha256=sha256(data).hexdigest()))
    db.commit()
    return ImageResult(assetId=asset_id, contentType="image/png", width=width, height=height)


@router.post("/jobs", status_code=202, response_model=JobAccepted, dependencies=write)
def create_job(payload: JobRequest, request: Request, owner: Creator, db: Db,
               key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
    digest = sha256(payload.model_dump_json(exclude_none=True).encode()).hexdigest()
    query = select(GenerationJob).where(GenerationJob.owner_id == owner, GenerationJob.idempotency_key == key)

    def current():
        prior = db.scalar(query)
        if prior and db.get(Game, prior.game_id).deleted_at is not None:
            raise missing()
        if prior and prior.request_hash != digest:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该次提交的内容已变更")
        return prior

    lock_creator_quota(db, owner)
    job = current()
    if job is None:
        submitted_at = now()
        start, end = daily_window(submitted_at)
        if submitted_jobs(db, owner, start, end) >= request.app.state.settings.creator_daily_job_limit:
            raise ApiError(429, "JOB_QUOTA_EXCEEDED", "今日生成次数已用完，配额将在北京时间零点重置")
        asset_ids = set(payload.imageAssetIds)
        if payload.coverAssetId is not None:
            asset_ids.add(payload.coverAssetId)
        for asset_id in asset_ids:
            asset = db.get(Asset, asset_id)
            if not asset or asset.owner_id != owner:
                raise missing()
        game = Game(owner_id=owner)
        db.add(game)
        db.flush()
        job = GenerationJob(owner_id=owner, game_id=game.id, prompt=payload.prompt,
                            idempotency_key=key, request_hash=digest, cover_asset_id=payload.coverAssetId,
                            created_at=submitted_at)
        db.add(job)
        try:
            db.flush()
            db.add_all(JobAsset(job_id=job.id, asset_id=asset_id, position=index)
                       for index, asset_id in enumerate(payload.imageAssetIds))
            append_event(db, job, "queued", "started", "任务已提交")
            db.commit()
        except IntegrityError:
            db.rollback()
            job = current()
            if job is None:
                raise
    return JobAccepted(jobId=job.id, status=job.status)


@router.get("/jobs/{jobId}", response_model=JobSnapshot)
def snapshot(jobId: UUID, owner: Creator, db: Db):
    job = db.scalar(select(GenerationJob).join(Game, Game.id == GenerationJob.game_id)
                    .where(GenerationJob.id == jobId, GenerationJob.owner_id == owner, Game.deleted_at.is_(None))
                    .with_for_update(read=True, of=GenerationJob))
    if job is None:
        raise missing()
    events = db.scalars(select(JobEvent).where(JobEvent.job_id == jobId).order_by(JobEvent.seq)).all()
    result = GameResult(gameId=job.game_id, versionId=job.planned_version_id) if job.status == "succeeded" else None
    failure = JobFailure(code=job.error_code, message=job.error_message, stage=job.current_stage) if job.error_code else None
    return JobSnapshot(jobId=job.id, status=job.status, currentStage=job.current_stage,
                       modelUsage=summarize_model_usage(db, job_id=job.id),
                       result=result, failure=failure, events=[EventResult(
                           seq=e.seq, agentName=e.agent_name, stage=e.stage, outcome=e.outcome,
                           message=e.message, occurredAt=as_utc(e.occurred_at), reworkRound=e.rework_round,
                           durationMs=e.duration_ms, errorCode=e.error_code,
                       ) for e in events])


@router.get("/games", response_model=CreatorGames)
def creator_games(owner: Creator, db: Db):
    records = db.execute(
        select(GenerationJob.id, GenerationJob.game_id, GenerationJob.status, GenerationJob.created_at,
               GenerationJob.prompt, GameVersion.title, GamePublication.version_id, Game.unpublished_at)
        .join(Game, Game.id == GenerationJob.game_id)
        .outerjoin(GameVersion, GameVersion.job_id == GenerationJob.id)
        .outerjoin(GamePublication, GamePublication.version_id == GameVersion.id)
        .where(GenerationJob.owner_id == owner, Game.deleted_at.is_(None))
        .order_by(GenerationJob.created_at.desc(), GenerationJob.id.desc())
    )
    items = []
    for job_id, game_id, status, created, prompt, title, publication, unpublished_at in records:
        if not title:
            summary = " ".join(prompt.split())
            title = summary if len(summary) <= 72 else summary[:71] + "…"
        items.append(CreatorGame(jobId=job_id, gameId=game_id, title=title, status=status,
                                 createdAt=as_utc(created), published=publication is not None,
                                 offline=unpublished_at is not None))
    return CreatorGames(items=items)


def owned_game(db, owner, game_id, *, lock=False, include_deleted=False):
    query = select(Game).where(Game.id == game_id, Game.owner_id == owner)
    if not include_deleted:
        query = query.where(Game.deleted_at.is_(None))
    # Serialize lifecycle changes while allowing foreign-key checks from the Worker.
    game = db.scalar(query.with_for_update(key_share=True) if lock else query)
    if game is None:
        raise missing()
    return game


def owned_version(db, game_id, version_id):
    version = db.get(GameVersion, version_id)
    if version is None:
        pending = db.scalar(select(GenerationJob.id).where(
            GenerationJob.game_id == game_id, GenerationJob.planned_version_id == version_id))
        if pending:
            raise ApiError(409, "VERSION_NOT_READY", "游戏版本尚未就绪")
        raise missing()
    if version.game_id != game_id:
        raise missing()
    return version


@router.post("/games/{gameId}/versions/{versionId}/preview", response_model=PreviewResult, dependencies=write)
def preview(gameId: UUID, versionId: UUID, request: Request, owner: Creator, db: Db):
    owned_game(db, owner, gameId)
    version = owned_version(db, gameId, versionId)
    try:
        manifest = Manifest.model_validate_json(request.app.state.storage.get(version.manifest_key))
    except (ObjectMissing, ValueError):
        raise ApiError(503, "SERVICE_UNAVAILABLE", "游戏资源暂时不可用") from None
    if (manifest.gameId, manifest.versionId) != (gameId, versionId):
        raise ApiError(503, "SERVICE_UNAVAILABLE", "游戏版本暂时不可用")
    settings = request.app.state.settings
    ticket, expires = issue(settings, versionId)
    return PreviewResult(entryUrl=f"{settings.runtime_origin}/preview/{ticket}/{versionId}/{manifest.entry}",
                         expiresAt=expires, instructions=version.instructions)


@router.put("/games/{gameId}/publication", response_model=PublicationResult, dependencies=write)
def publish(gameId: UUID, payload: PublicationRequest, request: Request, owner: Creator, db: Db):
    game = owned_game(db, owner, gameId, lock=True)
    version = owned_version(db, gameId, payload.versionId)
    publication = db.get(GamePublication, gameId)
    if publication is None:
        publication = GamePublication(game_id=gameId, version_id=version.id)
        db.add(publication)
    elif publication.version_id != version.id:
        publication.version_id = version.id
        publication.published_at = now()
    game.unpublished_at = None
    db.commit()
    log("api", "publication", requestId=request.state.request_id, gameId=gameId, versionId=version.id, result="ok")
    return PublicationResult(gameId=gameId, versionId=version.id, publishedAt=as_utc(publication.published_at))


@router.post("/games/{gameId}/unpublish", status_code=204, dependencies=write)
def unpublish(gameId: UUID, request: Request, owner: Creator, db: Db):
    game = owned_game(db, owner, gameId, lock=True)
    publication = db.get(GamePublication, gameId)
    if publication is not None:
        version_id = publication.version_id
        db.delete(publication)
        game.unpublished_at = now()
        db.commit()
        log("api", "game.unpublish", requestId=request.state.request_id, gameId=gameId,
            versionId=version_id, ownerId=owner, result="ok")
    return Response(status_code=204)


@router.delete("/games/{gameId}", status_code=204, dependencies=write)
def delete_game(gameId: UUID, request: Request, owner: Creator, db: Db):
    game = owned_game(db, owner, gameId, lock=True, include_deleted=True)
    if game.deleted_at is not None:
        return Response(status_code=204)
    game.deleted_at = now()
    publication = db.get(GamePublication, gameId)
    if publication is not None:
        db.delete(publication)
    jobs = db.scalars(select(GenerationJob).where(
        GenerationJob.game_id == gameId, GenerationJob.status.in_(("pending", "running")),
    ).with_for_update()).all()
    for job in jobs:
        job.lease_token = job.lease_expires_at = None
        finish_job(db, job, "failed", "deleted", "GAME_DELETED", "作品已删除，生成任务已停止")
    db.commit()
    log("api", "game.delete", requestId=request.state.request_id, gameId=gameId, ownerId=owner, result="ok")
    return Response(status_code=204)
