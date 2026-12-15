from datetime import datetime
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.auth import Db
from app.api.common import ApiError
from app.core.logging import log
from app.db.models import Game, GamePublication, GameVersion, User, as_utc
from app.runtime.manifest import Manifest
from app.storage.oss import ObjectMissing


router = APIRouter(prefix="/api/v1", tags=["Discovery"])


class GameCard(BaseModel):
    gameId: UUID
    title: str
    description: str
    authorName: str
    coverUrl: str
    tags: list[str]
    publishedAt: datetime


class Feed(BaseModel):
    items: list[GameCard]


class PlayGame(GameCard):
    versionId: UUID
    entryUrl: str
    instructions: str


class PlayEvent(BaseModel):
    stage: Literal["resolve", "download", "initialize"]
    outcome: Literal["succeeded", "failed"]
    versionId: UUID | None = None
    errorCode: str | None = Field(default=None, pattern=r"^[A-Z0-9_]{1,64}$")
    requestId: UUID | None = None


class TelemetryLimit:
    def __init__(self):
        self.counts = {}
        self.window = int(monotonic() // 60)
        self.lock = Lock()

    def accepts(self, client):
        window = int(monotonic() // 60)
        with self.lock:
            if window != self.window:
                self.counts.clear()
                self.window = window
            count = self.counts.get(client, 0)
            if count >= 90 or (client not in self.counts and len(self.counts) >= 2000):
                return False
            self.counts[client] = count + 1
        return True


def public_versions():
    return (select(GamePublication, GameVersion, User.display_name)
            .join(GameVersion, GamePublication.version_id == GameVersion.id)
            .join(Game, Game.id == GamePublication.game_id).join(User, User.id == Game.owner_id)
            .where(Game.deleted_at.is_(None)))


def public_url(request, version, path):
    origin = request.app.state.settings.runtime_origin
    return f"{origin}/public/{version.game_id}/{version.id}/{path}"


def card(request, publication, version, author):
    return GameCard(
        gameId=publication.game_id, title=version.title, description=version.description,
        authorName=author, coverUrl=public_url(request, version, version.cover_path),
        tags=version.tags, publishedAt=as_utc(publication.published_at),
    )


@router.get("/home/games", response_model=Feed)
def home(request: Request, db: Db):
    records = db.execute(public_versions().order_by(GamePublication.published_at.desc(), GamePublication.game_id))
    return {"items": [card(request, *record) for record in records]}


@router.get("/play/games/{gameId}", response_model=PlayGame)
def play(gameId: UUID, request: Request, db: Db):
    row = db.execute(public_versions().where(GamePublication.game_id == gameId)).first()
    if row is None:
        raise ApiError(404, "GAME_NOT_PUBLISHED", "游戏尚未发布或不存在")
    publication, version, author = row
    try:
        manifest = Manifest.model_validate_json(request.app.state.storage.get(version.manifest_key))
    except (ObjectMissing, ValueError):
        log("api", "play.resolve", requestId=request.state.request_id, gameId=gameId, versionId=version.id, result="invalid_manifest")
        raise ApiError(503, "SERVICE_UNAVAILABLE", "游戏资源暂时不可用") from None
    if manifest.versionId != version.id or manifest.gameId != gameId:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "游戏版本暂时不可用")
    log("api", "play.resolve", requestId=request.state.request_id, gameId=gameId, versionId=version.id, result="ok")
    return PlayGame(**card(request, publication, version, author).model_dump(), versionId=version.id,
                    entryUrl=public_url(request, version, manifest.entry), instructions=version.instructions)


@router.post("/play/games/{gameId}/events", status_code=204)
def play_event(gameId: UUID, event: PlayEvent, request: Request, db: Db):
    client = request.client.host if request.client else "unknown"
    if not request.app.state.telemetry_limit.accepts(client):
        raise ApiError(429, "RATE_LIMITED", "请稍后重试")
    if event.versionId:
        version = db.get(GameVersion, event.versionId)
        if not version or version.game_id != gameId:
            raise ApiError(422, "VALIDATION_ERROR", "游戏版本不匹配")
    log("api", "play.browser", requestId=request.state.request_id, parentRequestId=event.requestId,
        gameId=gameId, versionId=event.versionId, stage=event.stage, result=event.outcome, errorCode=event.errorCode)
    return Response(status_code=204)
