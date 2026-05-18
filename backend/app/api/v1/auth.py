"""
账号认证 API。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.models import User, utcnow
from app.core.ownership import claim_legacy_threads_for_user
from app.core.security import (
    clear_auth_cookie,
    decode_access_token,
    hash_password,
    normalize_username,
    password_version,
    set_auth_cookie,
    validate_password,
    validate_username,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthCredentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserResponse(BaseModel):
    id: int
    username: str
    created_at: datetime


class AuthResponse(BaseModel):
    user: UserResponse


class MessageResponse(BaseModel):
    message: str


def _to_user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, username=user.username, created_at=user.created_at)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def _find_user_by_username(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(select(User).where(User.username == normalize_username(username)))
    return result.scalar_one_or_none()


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    settings = get_settings()
    token = request.cookies.get(settings.auth_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录",
        )

    payload = decode_access_token(token)
    try:
        user_id = int(payload.get("sub") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录状态无效，请重新登录",
        ) from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在，请重新登录",
        )

    token_password_version = int(payload.get("pwdv") or 0)
    if token_password_version != password_version(user.password_changed_at):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="密码已修改，请重新登录",
        )
    return user


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=AuthResponse)
async def register(
    payload: AuthCredentials,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    username = validate_username(payload.username)
    validate_password(payload.password)

    existing_user = await _find_user_by_username(db, username)
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="用户名已存在",
        )

    user_count_result = await db.execute(select(func.count(User.id)))
    is_first_user = int(user_count_result.scalar_one() or 0) == 0

    now = utcnow()
    user = User(
        username=username,
        password_hash=hash_password(payload.password),
        password_changed_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    await db.flush()
    if is_first_user:
        await claim_legacy_threads_for_user(db, user_id=user.id)

    await db.commit()
    await db.refresh(user)
    set_auth_cookie(response, user)
    return AuthResponse(user=_to_user_response(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: AuthCredentials,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    settings = get_settings()
    user = await _find_user_by_username(db, payload.username)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )

    now = datetime.now(timezone.utc)
    locked_until = _aware(user.locked_until)
    if locked_until and locked_until > now:
        remaining = max(1, int((locked_until - now).total_seconds()))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": "登录失败次数过多，请稍后再试",
                "retry_after_seconds": remaining,
            },
        )
    if locked_until and locked_until <= now:
        user.failed_login_count = 0
        user.locked_until = None

    if not verify_password(payload.password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_failure_limit:
            user.locked_until = now + timedelta(seconds=settings.login_cooldown_seconds)
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "message": "登录失败次数过多，请稍后再试",
                    "retry_after_seconds": settings.login_cooldown_seconds,
                },
            )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )

    user.failed_login_count = 0
    user.locked_until = None
    user.updated_at = utcnow()
    await db.commit()
    await db.refresh(user)
    set_auth_cookie(response, user)
    return AuthResponse(user=_to_user_response(user))


@router.post("/logout", response_model=MessageResponse)
async def logout(response: Response) -> MessageResponse:
    clear_auth_cookie(response)
    return MessageResponse(message="已退出登录")


@router.get("/me", response_model=AuthResponse)
async def me(current_user: User = Depends(get_current_user)) -> AuthResponse:
    return AuthResponse(user=_to_user_response(current_user))


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    validate_password(payload.new_password)
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前密码不正确",
        )

    current_user.password_hash = hash_password(payload.new_password)
    current_user.password_changed_at = utcnow()
    current_user.failed_login_count = 0
    current_user.locked_until = None
    current_user.updated_at = utcnow()
    await db.commit()
    clear_auth_cookie(response)
    return MessageResponse(message="密码已修改，请重新登录")
