from datetime import datetime
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import false, func, select

from app.api.auth import Creator, Db, session_for
from app.api.common import ApiError, check_origin
from app.core.logging import log
from app.db.models import Game, GamePlay, GamePublication, GameReaction, GameVersion, User, as_utc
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
    likeCount: int
    playCount: int
    liked: bool
    favorited: bool


class Feed(BaseModel):
    items: list[GameCard]


class PlayGame(GameCard):
    versionId: UUID
    entryUrl: str
    instructions: str


class GameDetails(GameCard):
    """Metadata for the standalone game details route."""


class ReactionRequest(BaseModel):
    enabled: bool


class PlayEvent(BaseModel):
    stage: Literal["resolve", "download", "initialize"]
    outcome: Literal["succeeded", "failed"]
    versionId: UUID | None = None
    errorCode: str | None = Field(default=None, pattern=r"^[A-Z0-9_]{1,64}$")
    requestId: UUID | None = None
    attemptId: UUID | None = None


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


def public_versions(viewer_id):
    likes = (select(func.count()).select_from(GameReaction)
             .where(GameReaction.game_id == GamePublication.game_id, GameReaction.kind == "like")
             .correlate(GamePublication).scalar_subquery())
    plays = (select(func.count()).select_from(GamePlay).where(GamePlay.game_id == GamePublication.game_id)
             .scalar_subquery())
    liked = favorited = false()
    if viewer_id is not None:
        reactions = (select(GameReaction.user_id).where(
            GameReaction.game_id == GamePublication.game_id, GameReaction.user_id == viewer_id,
        ).correlate(GamePublication))
        liked = reactions.where(GameReaction.kind == "like").exists()
        favorited = reactions.where(GameReaction.kind == "favorite").exists()
    return (select(GamePublication, GameVersion, User.display_name, likes, plays, liked, favorited)
            .join(GameVersion, GamePublication.version_id == GameVersion.id)
            .join(Game, Game.id == GamePublication.game_id).join(User, User.id == Game.owner_id)
            .where(Game.deleted_at.is_(None)))


def public_url(request, version, path):
    origin = request.app.state.settings.runtime_origin
    return f"{origin}/public/{version.game_id}/{version.id}/{path}"


def card(request, publication, version, author, likes, plays, liked, favorited):
    return GameCard(
        gameId=publication.game_id, title=version.title, description=version.description,
        authorName=author, coverUrl=public_url(request, version, version.cover_path),
        tags=version.tags, publishedAt=as_utc(publication.published_at),
        likeCount=likes, playCount=plays, liked=liked, favorited=favorited,
    )


def private_viewer(request, response, db):
    response.headers["Cache-Control"] = "private, no-store"
    session = session_for(request, db)
    return session.user_id if session else None


@router.get("/home/games", response_model=Feed)
def home(request: Request, response: Response, db: Db):
    viewer = private_viewer(request, response, db)
    records = db.execute(public_versions(viewer).order_by(GamePublication.published_at.desc(), GamePublication.game_id))
    return {"items": [card(request, *record) for record in records]}


@router.get("/home/favorites", response_model=Feed)
def favorites(request: Request, response: Response, owner: Creator, db: Db):
    records = db.execute(
        public_versions(owner).join(GameReaction, GameReaction.game_id == GamePublication.game_id)
        .where(GameReaction.user_id == owner, GameReaction.kind == "favorite")
        .order_by(GamePublication.published_at.desc(), GamePublication.game_id)
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {"items": [card(request, *record) for record in records]}


def public_version(db, game_id, viewer):
    row = db.execute(public_versions(viewer).where(GamePublication.game_id == game_id)).first()
    if row is None:
        raise ApiError(404, "GAME_NOT_PUBLISHED", "游戏尚未发布或不存在")
    return row


@router.get("/home/games/{gameId}", response_model=GameDetails)
def details(gameId: UUID, request: Request, response: Response, db: Db):
    return card(request, *public_version(db, gameId, private_viewer(request, response, db)))


def lock_publication(db, game_id):
    # Match the game row lock used by publish, unpublish and delete.
    game = db.scalar(select(Game).where(Game.id == game_id).with_for_update(key_share=True))
    return db.get(GamePublication, game_id) if game and game.deleted_at is None else None


def set_reaction(db, game_id, owner, kind, enabled):
    if lock_publication(db, game_id) is None:
        raise ApiError(404, "GAME_NOT_PUBLISHED", "游戏尚未发布或不存在")
    reaction = db.get(GameReaction, (game_id, kind, owner))
    if enabled and reaction is None:
        db.add(GameReaction(game_id=game_id, kind=kind, user_id=owner))
    elif not enabled and reaction is not None:
        db.delete(reaction)
    db.commit()


@router.put("/home/games/{gameId}/like", status_code=204, dependencies=[Depends(check_origin)])
def like(gameId: UUID, payload: ReactionRequest, owner: Creator, db: Db):
    set_reaction(db, gameId, owner, "like", payload.enabled)


@router.put("/home/games/{gameId}/favorite", status_code=204, dependencies=[Depends(check_origin)])
def favorite(gameId: UUID, payload: ReactionRequest, owner: Creator, db: Db):
    set_reaction(db, gameId, owner, "favorite", payload.enabled)


@router.get("/play/games/{gameId}", response_model=PlayGame)
def play(gameId: UUID, request: Request, response: Response, db: Db):
    row = public_version(db, gameId, private_viewer(request, response, db))
    version = row[1]
    try:
        manifest = Manifest.model_validate_json(request.app.state.storage.get(version.manifest_key))
    except (ObjectMissing, ValueError):
        log("api", "play.resolve", requestId=request.state.request_id, gameId=gameId, versionId=version.id, result="invalid_manifest")
        raise ApiError(503, "SERVICE_UNAVAILABLE", "游戏资源暂时不可用") from None
    if manifest.versionId != version.id or manifest.gameId != gameId:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "游戏版本暂时不可用")
    log("api", "play.resolve", requestId=request.state.request_id, gameId=gameId, versionId=version.id, result="ok")
    return PlayGame(**card(request, *row).model_dump(), versionId=version.id,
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
    if event.stage == "initialize" and event.outcome == "succeeded" and event.attemptId and event.versionId:
        check_origin(request)
        publication = lock_publication(db, gameId)
        if publication and publication.version_id == event.versionId:
            if db.get(GamePlay, (gameId, event.attemptId)) is None:
                db.add(GamePlay(game_id=gameId, attempt_id=event.attemptId, version_id=event.versionId))
                db.commit()
    log("browser", "play.browser", requestId=request.state.request_id, parentRequestId=event.requestId,
        gameId=gameId, versionId=event.versionId, stage=event.stage, result=event.outcome,
        errorCode=event.errorCode, attemptId=event.attemptId)
    return Response(status_code=204)
