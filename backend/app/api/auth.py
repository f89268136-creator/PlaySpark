from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated
from unicodedata import normalize
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DatabaseSession

from app.api.common import ApiError, check_origin, database
from app.api.email_verification import CODE_SECONDS, RESEND_SECONDS, consume_code, issue_code
from app.db.models import Session, User, now


router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])
Db = Annotated[DatabaseSession, Depends(database)]
COOKIE = "playspark_session"
LIFETIME = timedelta(days=7)
hasher = PasswordHasher()
DUMMY_HASH = hasher.hash(token_urlsafe(32))


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)


EmailCode = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Registration(Credentials):
    code: EmailCode


class EmailCodeRequest(BaseModel):
    email: EmailStr


class EmailCodeSent(BaseModel):
    expiresInSeconds: int
    resendAfterSeconds: int


class PublicUser(BaseModel):
    id: UUID
    email: str
    displayName: str
    username: str | None


class UsernameRequest(BaseModel):
    username: str = Field(max_length=80)


class UserResponse(BaseModel):
    user: PublicUser


class SessionResponse(BaseModel):
    authenticated: bool
    user: PublicUser | None


def public_user(user):
    return PublicUser(id=user.id, email=user.email_normalized, displayName=user.display_name,
                      username=user.display_name if user.username_normalized is not None else None)


def session_for(request, db):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.scalar(select(Session).where(
        Session.token_hash == sha256(token.encode()).hexdigest(),
        Session.expires_at > now(), Session.revoked_at.is_(None),
    ))


def creator(request: Request, db: Db):
    session = session_for(request, db)
    if session is None:
        raise ApiError(401, "AUTH_REQUIRED", "请先登录")
    return session.user_id


Creator = Annotated[UUID, Depends(creator)]


@router.post("/email/verification", status_code=202, response_model=EmailCodeSent, dependencies=[Depends(check_origin)])
def send_email_verification(payload: EmailCodeRequest, request: Request, db: Db):
    email = payload.email.lower()
    if db.scalar(select(User.id).where(User.email_normalized == email)) is not None:
        raise ApiError(409, "EMAIL_IN_USE", "该邮箱已注册")
    issue_code(db, email, request.app.state.send_verification_email)
    return EmailCodeSent(expiresInSeconds=CODE_SECONDS, resendAfterSeconds=RESEND_SECONDS)


@router.post("/register", status_code=201, response_model=UserResponse, dependencies=[Depends(check_origin)])
def register(credentials: Registration, db: Db):
    email = credentials.email.lower()
    if db.scalar(select(User.id).where(User.email_normalized == email)) is not None:
        raise ApiError(409, "EMAIL_IN_USE", "该邮箱已注册")
    consume_code(db, email, credentials.code)
    user_id = uuid4()
    user = User(id=user_id, email_normalized=email, password_hash=hasher.hash(credentials.password),
                display_name=f"玩家 {user_id.hex[:6]}", email_verified_at=now())
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        raise ApiError(409, "EMAIL_IN_USE", "该邮箱已注册") from None
    return {"user": public_user(user)}


@router.post("/login", response_model=UserResponse, dependencies=[Depends(check_origin)])
def login(credentials: Credentials, request: Request, response: Response, db: Db):
    user = db.scalar(select(User).where(User.email_normalized == credentials.email.lower()))
    password_hash = user.password_hash if user else None
    try:
        valid = hasher.verify(password_hash or DUMMY_HASH, credentials.password)
    except (InvalidHashError, VerifyMismatchError):
        valid = False
    if not password_hash or not valid:
        raise ApiError(401, "INVALID_CREDENTIALS", "邮箱或密码有误")
    sign_in(user, request, response, db)
    return {"user": public_user(user)}


def sign_in(user, request, response, db):
    signed_in_at = now()
    user.last_login_at = signed_in_at
    old_session = session_for(request, db)
    if old_session:
        old_session.revoked_at = signed_in_at
    token = token_urlsafe(32)
    db.add(Session(user_id=user.id, token_hash=sha256(token.encode()).hexdigest(),
                   created_at=signed_in_at, expires_at=signed_in_at + LIFETIME))
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax",
                        secure=request.app.state.settings.app_origin.startswith("https://"),
                        max_age=int(LIFETIME.total_seconds()))


@router.post("/logout", status_code=204, dependencies=[Depends(check_origin)])
def logout(request: Request, db: Db):
    session = session_for(request, db)
    if not session:
        raise ApiError(401, "AUTH_REQUIRED", "请先登录")
    session.revoked_at = now()
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, httponly=True, samesite="lax",
                           secure=request.app.state.settings.app_origin.startswith("https://"))
    return response


@router.get("/session", response_model=SessionResponse)
def session_view(request: Request, db: Db):
    session = session_for(request, db)
    return {"authenticated": bool(session), "user": public_user(db.get(User, session.user_id)) if session else None}


@router.put("/profile/username", response_model=UserResponse, dependencies=[Depends(check_origin)])
def set_username(payload: UsernameRequest, owner: Creator, db: Db):
    username = normalize("NFKC", payload.username).strip()
    if not 2 <= len(username) <= 24 or any(not (char.isalnum() or char in "_-") for char in username):
        raise ApiError(422, "INVALID_USERNAME", "用户名需为 2–24 个字，可用文字、数字、下划线和连字符")
    user = db.get(User, owner)
    user.display_name = username
    user.username_normalized = normalize("NFKC", username.casefold())
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "USERNAME_IN_USE", "这个用户名已被使用，请换一个") from None
    return {"user": public_user(user)}
