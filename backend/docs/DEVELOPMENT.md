# Backend Development

Run commands from the ThinkMesh root unless specified otherwise. See the root README for installation and Docker setup.

## Dependencies

`backend/pyproject.toml` owns direct dependencies and development extras. `backend/uv.lock` records the full compatible resolution. `backend/requirements.txt` is generated, not manually edited, and is the production Docker install input.

After changing dependencies:

```powershell
uv sync --directory backend --extra dev
uv export --directory backend --frozen --no-dev --no-hashes --no-emit-project --output-file requirements.txt
uv export --directory backend --frozen --extra dev --no-hashes --no-emit-project --output-file requirements-dev.txt
```

The output file is relative to the backend project directory. When using the setup-machine binary, replace `uv` with `.\backend\.tools\uv.exe` and set `$env:UV_PYTHON_INSTALL_DIR = "$PWD\backend\.tools\python"` if needed.

## Settings

Settings read the root `.env`, followed by optional `backend/.env`; process environment wins. Never put real settings in `.env.example`. `DATABASE_URL` must use `postgresql+psycopg://`; `REDIS_URL` must use `redis://` or `rediss://`. Root `.env` interpolation resolves the sample database and Redis passwords. Do not use secrets containing URI delimiters without proper URI encoding.

The API can run without dependencies for UI development, but readiness is deliberately degraded. The worker refuses to start without `REDIS_URL`. Set `ENVIRONMENT=production` to hide OpenAPI/documentation endpoints; that setting alone is not production hardening.

## Alembic

```powershell
.\backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini heads
.\backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
```

Docker Compose applies domain migrations and initializes LangGraph storage at backend startup. Add new models to Alembic's metadata before generating revisions. Its autogenerate filter excludes LangGraph-owned tables. All domain changes require reviewed migrations. Never print connection strings in logs or CI.

## Verification Gates

Unit tests may mock external services. The opt-in infrastructure test connects to the configured actual PostgreSQL and Redis instances. Do not replace that test with mocks or interpret a skipped integration test as a passing one.

Verified Docker checks (all application services were healthy on November 18, 2026):

```powershell
docker compose config --quiet
docker compose up --build --wait
docker compose ps
docker compose exec worker celery -A app.tasks.celery_app:celery_app inspect ping
docker compose --profile test run --build --rm tests
docker compose exec backend python -m alembic -c alembic.ini upgrade head
```

The test container enables the actual database/Redis integration test, uses the internal service URLs, and runs as the non-root application user. External research-provider calls remain opt-in with `THINKMESH_PROVIDER_SMOKE=1`.

Windows Application Control blocked the host psycopg binary during verification. Do not change host security policy to run tests: use the Linux test profile instead. The research-only tests may run natively if their dependencies are permitted, but this does not establish that the database driver works on the host.

`scripts/setup_env.py` generates local credentials without displaying them, preserves existing configuration, and chooses free published ports. This setup selected PostgreSQL port 5433 to avoid another local service. Secrets are generated only into the Git-ignored root `.env`, never into source or fixtures.

The collection CLI's writable `/app/storage` is bind-mounted to `backend/storage` in the application services. Test images do not expose additional ports. The `test` profile is not included in normal application startup.