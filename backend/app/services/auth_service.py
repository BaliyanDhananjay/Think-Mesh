import hashlib
import secrets
import threading
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy import select

from app.dependencies import Database, get_redis
from app.models.accounts import AuthSession
from app.schemas.auth import TokenPair

ACCESS_SECONDS = 900
REFRESH_SECONDS = 30 * 24 * 3600
hasher = PasswordHasher()
# Each argon2 hash holds 64 MiB; cap concurrent hashing so a login burst cannot exhaust memory.
hashing_slots = threading.BoundedSemaphore(4)
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    with hashing_slots:
        return hasher.hash(password)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    return hash_password(secrets.token_urlsafe(32))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def unauthorized() -> HTTPException:
    return HTTPException(401, "invalid_credentials", headers={"WWW-Authenticate": "Bearer"})


def rotate_tokens(session: AuthSession, *, new: bool = False) -> TokenPair:
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    now = datetime.now(UTC)
    if new:
        session.refresh_expires_at = now + timedelta(seconds=REFRESH_SECONDS)
    session.access_digest, session.refresh_digest = token_digest(access), token_digest(refresh)
    session.access_expires_at = min(
        now + timedelta(seconds=ACCESS_SECONDS), session.refresh_expires_at
    )
    return TokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=int((session.access_expires_at - now).total_seconds()),
    )


def verify_password(password_hash: str | None, password: str) -> bool:
    stored = password_hash or dummy_hash()
    try:
        with hashing_slots:
            return hasher.verify(stored, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def current_session(
    db: Database,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> AuthSession:
    if not credentials or not 32 <= len(credentials.credentials) <= 128:
        raise unauthorized()
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.access_digest == token_digest(credentials.credentials),
            AuthSession.access_expires_at > datetime.now(UTC),
        )
    )
    if not session:
        raise unauthorized()
    return session


ActiveSession = Annotated[AuthSession, Depends(current_session)]


async def auth_rate_limit(request: Request) -> None:
    redis = get_redis(request)
    if redis is None:
        raise HTTPException(503, "auth_temporarily_unavailable")
    host = request.client.host if request.client else "unknown"
    window = int(datetime.now(UTC).timestamp()) // 60
    # Separate buckets per route, so routine token refreshes never lock out sign-in.
    key = f"thinkmesh:auth-rate:{request.url.path}:{token_digest(host)}:{window}"
    try:
        async with redis.pipeline(transaction=True) as batch:
            count, _ = await batch.incr(key).expire(key, 60).execute()
    except RedisError:
        raise HTTPException(503, "auth_temporarily_unavailable") from None
    if count > 30:
        raise HTTPException(429, "auth_rate_limited", headers={"Retry-After": "60"})
