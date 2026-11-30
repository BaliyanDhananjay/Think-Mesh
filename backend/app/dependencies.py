from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from redis.asyncio import Redis
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.database.session import session_scope


def get_database_engine(request: Request) -> Engine | None:
    return request.app.state.database_engine


def get_redis(request: Request) -> Redis | None:
    return request.app.state.redis


def get_session(
    engine: Annotated[Engine | None, Depends(get_database_engine)],
) -> Iterator[Session]:
    if engine is None:
        raise HTTPException(503, "database_unavailable")
    yield from session_scope(engine)


Database = Annotated[Session, Depends(get_session)]
