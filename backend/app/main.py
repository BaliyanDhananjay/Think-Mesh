import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app import __version__
from app.api.v1.artifacts import router as artifact_router
from app.api.v1.auth import router as auth_router
from app.api.v1.conversation import router as conversation_router
from app.api.v1.events import router as event_router
from app.api.v1.health import router as health_router
from app.api.v1.research import router as research_router
from app.config import Settings, get_settings
from app.database.session import create_database_engine
from app.utils.logging import configure_logging

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        engine = create_database_engine(settings.database_url)
        redis = (
            Redis.from_url(
                settings.redis_url,
                socket_connect_timeout=3,
                socket_timeout=3,
                decode_responses=True,
            )
            if settings.redis_url
            else None
        )
        application.state.database_engine = engine
        application.state.redis = redis
        application.state.settings = settings
        logger.info("application.started")
        try:
            yield
        finally:
            if redis is not None:
                await redis.aclose()
            if engine is not None:
                engine.dispose()
            logger.info("application.stopped")

    application = FastAPI(
        title="ThinkMesh API",
        version=__version__,
        description="Autonomous multi-agent research platform.",
        lifespan=lifespan,
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.environment != "production" else None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[str(settings.frontend_url).rstrip("/")],
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=[
            "Accept",
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "Last-Event-ID",
        ],
        expose_headers=["X-Request-ID"],
    )

    @application.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        detail = [{"loc": item["loc"], "type": item["type"]} for item in error.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.exception_handler(OperationalError)
    @application.exception_handler(SQLAlchemyTimeoutError)
    async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
        logger.warning("database.unavailable", extra={"error": type(error).__name__})
        return JSONResponse(status_code=503, content={"detail": "database_unavailable"})

    @application.middleware("http")
    async def request_metadata(request: Request, call_next):
        request_id = str(uuid4())
        request.state.request_id = request_id
        started = perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Cache-Control"] = "no-store"
        logger.info(
            "http.request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": (
                    request.scope["route"].path if request.scope.get("route") else "unmatched"
                ),
                "status_code": response.status_code,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            },
        )
        return response

    application.include_router(health_router, prefix="/api/v1")
    application.include_router(auth_router, prefix="/api/v1")
    application.include_router(research_router, prefix="/api/v1")
    application.include_router(artifact_router, prefix="/api/v1")
    application.include_router(event_router, prefix="/api/v1")
    application.include_router(conversation_router, prefix="/api/v1")
    return application


app = create_app()
