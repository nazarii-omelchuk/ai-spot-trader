"""Local single-user authentication: setup, login, logout, me."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import delete, select, update

from app.api.deps import CurrentUser, DBSession
from app.config import settings
from app.core.security import hash_password, hash_token, new_session_token, verify_password
from app.models import AuthSession, User, utcnow
from app.schemas import (
    AuthStatusResponse,
    LoginRequest,
    SetupRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Dummy hash keeps timing similar when the username does not exist.
_DUMMY_HASH = hash_password("timing-equalizer-password")


def _bearer_raw_token(request: Request) -> str | None:
    authorization = request.headers.get("Authorization", "")
    if authorization.startswith("Bearer "):
        return authorization[7:]
    return None


async def _create_session(db, user: User) -> TokenResponse:
    raw, token_hash = new_session_token()
    expires = utcnow() + dt.timedelta(hours=settings.auth_token_ttl_hours)
    db.add(AuthSession(token_hash=token_hash, user_id=user.id, expires_at=expires))
    await db.execute(delete(AuthSession).where(AuthSession.expires_at <= utcnow()))
    await db.commit()
    return TokenResponse(token=raw, expires_at=expires.isoformat(timespec="seconds"))


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status(db: DBSession, request: Request) -> AuthStatusResponse:
    user = await db.scalar(select(User).limit(1))
    configured = user is not None
    authenticated = False
    raw_token = _bearer_raw_token(request)
    if configured and raw_token is not None:
        row = await db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(raw_token)))
        authenticated = bool(row and not row.revoked and row.expires_at > utcnow())
    return AuthStatusResponse(configured=configured, authenticated=authenticated)


@router.post("/setup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def setup(body: SetupRequest, db: DBSession) -> TokenResponse:
    if len(body.password) < settings.password_min_length:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Password must be at least {settings.password_min_length} characters",
        )
    if await db.scalar(select(User).limit(1)) is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Access is already configured. Please log in.")
    user = User(username=body.username, password_hash=hash_password(body.password))
    db.add(user)
    await db.flush()
    return await _create_session(db, user)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, db: DBSession) -> TokenResponse:
    user = await db.scalar(select(User).where(User.username == body.username))
    stored = user.password_hash if user is not None else _DUMMY_HASH
    valid = verify_password(body.password, stored)
    if user is None or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    return await _create_session(db, user)


@router.post("/logout")
async def logout(db: DBSession, user: CurrentUser, request: Request) -> dict[str, str]:
    raw_token = _bearer_raw_token(request)
    if raw_token:
        await db.execute(
            update(AuthSession).where(AuthSession.token_hash == hash_token(raw_token)).values(revoked=True)
        )
        await db.commit()
    return {"status": "ok"}


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser) -> UserResponse:
    return UserResponse(
        username=user.username,
        created_at=user.created_at.isoformat(timespec="seconds") if user.created_at else "",
    )
