import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import Engine, text
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.dependencies import get_database_engine, get_redis

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])
DependencyStatus = Literal["ok", "unavailable", "not_configured"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str = "ThinkMesh API"
    version: str = __version__
    checks: dict[str, DependencyStatus]


def check_database(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


async def database_status(engine: Engine | None) -> DependencyStatus:
    if engine is None:
        return "not_configured"
    try:
        await asyncio.wait_for(run_in_threadpool(check_database, engine), timeout=4)
        return "ok"
    except Exception:
        logger.warning("dependency.unavailable", extra={"dependency": "postgresql"})
        return "unavailable"


async def redis_status(redis: Redis | None) -> DependencyStatus:
    if redis is None:
        return "not_configured"
    try:
        await asyncio.wait_for(redis.ping(), timeout=4)
        return "ok"
    except Exception:
        logger.warning("dependency.unavailable", extra={"dependency": "redis"})
        return "unavailable"


@router.get("", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", checks={"api": "ok"})


@router.get("/ready", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
async def ready(
    response: Response,
    engine: Engine | None = Depends(get_database_engine),
    redis: Redis | None = Depends(get_redis),
) -> HealthResponse:
    database, cache = await asyncio.gather(database_status(engine), redis_status(redis))
    available = database == "ok" and cache == "ok"
    response.status_code = 200 if available else 503
    return HealthResponse(
        status="ok" if available else "degraded",
        checks={"api": "ok", "postgresql": database, "redis": cache},
    )
