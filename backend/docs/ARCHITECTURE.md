# Backend Architecture

## Foundation Decisions

The React application calls a same-origin `/api/v1` proxy. Only FastAPI will call LLM/search providers. Provider credentials never enter the browser build or graph state. The development Vite proxy and container Nginx proxy use the same path contract.

FastAPI owns request validation, authentication, authorization, and session/job creation. Celery runs long research workflows outside HTTP requests. PostgreSQL is the source of truth; Redis is the broker and an authentication throttle, not permanent research storage. LangGraph owns bounded transitions and checkpointed execution. No vector database is needed initially.

`GET /api/v1/health` is liveness and does not connect to dependencies. `GET /api/v1/health/ready` runs a real PostgreSQL `SELECT 1` and Redis `PING` concurrently, with bounded timeouts. Its contract is:

```json
{
  "status": "degraded",
  "service": "ThinkMesh API",
  "version": "0.1.0",
  "checks": {"api": "ok", "postgresql": "not_configured", "redis": "not_configured"}
}
```

Readiness returns HTTP 200 only when both dependencies respond; otherwise HTTP 503. Dependency failures are sanitized. Health routes are intentionally public and disclose no credentials or provider settings. Readiness does not check model credentials or guarantee worker availability.

The database engine and Redis client are application-lifecycle resources; connections are closed on shutdown. SQLAlchemy uses psycopg 3, connection pre-ping, bounded pool acquisition, and database connection/statement timeouts. Alembic manages account, session, and research artifacts. The LangGraph saver manages its own separate tables.

The API persists a queued job and event before attempting to publish to Redis. Celery receives only a research ID and attempt. A PostgreSQL advisory lock excludes concurrent executions of the same job; a worker reuses the saved checkpoint for that attempt. Final artifacts and the terminal status commit in one transaction. Reconciliation republishes queued and stale jobs. Provider calls in an unfinished stage can be repeated after interruption. Use Linux containers for the worker.

## Responsibility Boundaries

- `app/main.py`: application creation/lifecycle, minimal CORS, security headers, generated request identifiers.
- `app/config.py`: server-only settings, environment parsing, explicit PostgreSQL/Redis protocol checks.
- `app/api/v1/health.py`: typed health responses and bounded dependency probes.
- `app/database/`: SQLAlchemy engine/session primitives and base metadata.
- `app/tasks/`: Celery bootstrap, workflow execution, and job reconciliation.
- `app/utils/logging.py`: JSON application logs with non-sensitive execution metadata.
- `migrations/`: versioned schema ownership; credentials are read from settings, not the Alembic config.

The planned agent, graph, tool, model, schema, and service packages will be created as working implementations in their phases, not filled with empty or fake integrations now.

## Security Boundary

This is local-only infrastructure. Published ports bind to loopback. Backend and frontend application containers run as non-root users. The database and Redis require configured passwords. CORS allows the configured frontend origin only. Default access logs are disabled in the documented launch commands to avoid retaining sensitive query strings. Application request logs use route templates, not raw query strings, and exclude headers and bodies.

Account credentials are hashed with Argon2id. Authentication uses explicit bearer headers and no ambient authentication cookies; refresh rotates both opaque tokens. Research and artifact reads check account ownership. Auth throttling uses Redis; production still needs deployment-level quotas, abuse monitoring, HTTPS, and stronger resource isolation. There is no arbitrary URL-fetch or code execution endpoint.

Structured logs and event streams expose execution summaries only, not private reasoning or raw model output.