"""
认证和密码安全工具。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, Response, status

from app.core.config import get_settings
from app.core.models import User

try:
    import jwt as pyjwt
except ModuleNotFoundError:  # pragma: no cover - depends on local environment
    pyjwt = None

try:
    from passlib.context import CryptContext
except ModuleNotFoundError:  # pragma: no cover - depends on local environment
    CryptContext = None

JWT_ALGORITHM = "HS256"
USERNAME_RE = re.compile(r"^[a-z0-9_]{3,32}$")
PBKDF2_PREFIX = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 260_000
password_context = (
    CryptContext(schemes=["bcrypt"], deprecated="auto") if CryptContext is not None else None
)


def normalize_username(username: str) -> str:
    return username.strip().lower()


def validate_username(username: str) -> str:
    normalized = normalize_username(username)
    if not USERNAME_RE.fullmatch(normalized):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="用户名只能包含 3-32 位小写字母、数字或下划线",
        )
    return normalized


def validate_password(password: str) -> None:
    settings = get_settings()
    if len(password) < settings.password_min_length:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"密码至少需要 {settings.password_min_length} 位",
        )


def hash_password(password: str) -> str:
    if password_context is not None:
        return password_context.hash(password)

    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    )
    encoded_digest = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return f"{PBKDF2_PREFIX}${PBKDF2_ITERATIONS}${salt}${encoded_digest}"


def verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith(f"{PBKDF2_PREFIX}$"):
        try:
            _, iterations, salt, expected_digest = password_hash.split("$", 3)
            digest = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                int(iterations),
            )
            encoded_digest = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(encoded_digest, expected_digest)

    if password_context is None:
        return False
    return password_context.verify(password, password_hash)


def password_version(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1_000_000)


def create_access_token(user: User) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    exp = int(now.timestamp()) + settings.auth_cookie_max_age_seconds
    payload: dict[str, Any] = {
        "sub": str(user.id),
        "username": user.username,
        "iat": int(now.timestamp()),
        "exp": exp,
        "pwdv": password_version(user.password_changed_at),
    }
    if pyjwt is not None:
        return pyjwt.encode(payload, settings.auth_secret_key, algorithm=JWT_ALGORITHM)
    return _encode_hs256_jwt(payload, settings.auth_secret_key)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    if pyjwt is not None:
        try:
            return pyjwt.decode(token, settings.auth_secret_key, algorithms=[JWT_ALGORITHM])
        except pyjwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="登录已过期，请重新登录",
            ) from exc
        except pyjwt.InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="登录状态无效，请重新登录",
            ) from exc
    return _decode_hs256_jwt(token, settings.auth_secret_key)


def set_auth_cookie(response: Response, user: User) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=create_access_token(user),
        max_age=settings.auth_cookie_max_age_seconds,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.auth_cookie_name,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def _base64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _base64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))


def _encode_hs256_jwt(payload: dict[str, Any], secret: str) -> str:
    header = {"alg": JWT_ALGORITHM, "typ": "JWT"}
    header_segment = _base64url_encode(
        json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    payload_segment = _base64url_encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_segment}.{payload_segment}.{_base64url_encode(signature)}"


def _decode_hs256_jwt(token: str, secret: str) -> dict[str, Any]:
    try:
        header_segment, payload_segment, signature_segment = token.split(".", 2)
        signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
        expected_signature = hmac.new(
            secret.encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        supplied_signature = _base64url_decode(signature_segment)
        if not hmac.compare_digest(expected_signature, supplied_signature):
            raise ValueError("invalid signature")

        header = json.loads(_base64url_decode(header_segment))
        if header.get("alg") != JWT_ALGORITHM:
            raise ValueError("invalid algorithm")
        payload = json.loads(_base64url_decode(payload_segment))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录状态无效，请重新登录",
        ) from exc

    exp = int(payload.get("exp") or 0)
    if exp and exp < int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期，请重新登录",
        )
    return payload
