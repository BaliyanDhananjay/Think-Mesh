# ThinkMesh

ThinkMesh is an evidence-first, multi-agent research workspace. It finds original sources, extracts supporting passages, and coordinates specialized agents to produce cited reports that can be inspected and exported.

## What It Does

- Creates background research jobs with live progress, history, cancellation, and retry.
- Collects original documents and connects report citations to saved sources and evidence.
- Uses planning, research, analysis, verification, writing, and review agents in a checkpointed workflow.
- Provides authenticated reports, Markdown and PDF exports, and follow-up answers based on stored excerpts.
- Evaluates citation and evidence integrity, while flagging reports that need human review.

Research results depend on the configured model and available sources. Citations and integrity checks do not guarantee that a report is accurate or complete; review important findings and their sources.

## Quick Start

You need Docker Desktop or Docker Engine with Docker Compose. From the project root:

1. Copy `.env.example` to `.env` and replace the database and Redis password placeholders with strong, unique values.
2. Configure `LLM_PROVIDER`, `LLM_MODEL`, and any required `LLM_API_KEY` in `.env`. See [LLM configuration](#llm-configuration) for provider options. Keep credentials server-side and never commit `.env`.
3. Start the stack:

  ```sh
  docker compose up --build --wait
  ```

4. Open [http://localhost:5173](http://localhost:5173), register an account, and start a research job. If `FRONTEND_PORT` is set in `.env`, use that port instead.

The API is available at [http://localhost:8000/docs](http://localhost:8000/docs) in development, unless `BACKEND_PORT` is changed. To stop the stack without deleting persistent data, run `docker compose down`.

## Architecture

The React and TypeScript frontend talks to a FastAPI backend. PostgreSQL stores accounts, research artifacts, and workflow checkpoints; Redis coordinates Celery jobs. A worker runs research workflows and a separate scheduler handles recovery and maintenance. Search and document retrieval supply original source material to the LangGraph agent workflow.

| Component | Technology |
| --- | --- |
| Frontend | React, TypeScript, Vite, TanStack Query |
| API and agents | Python, FastAPI, LangGraph |
| Jobs and persistence | Celery, Redis, PostgreSQL |
| Deployment | Docker Compose, Nginx |

**Status:** The research workspace, evaluation tool, production Compose override, and CI workflow are implemented. Follow-up returns cited excerpts from saved research without making an LLM call.

**Live run verified once, with caveats.** On 2026-11-30 the evaluation tool ran one question end to end (browser-independent, real API, worker, PostgreSQL and web retrieval) with Groq's free tier and the open-weight `openai/gpt-oss-120b`. It passed the integrity checks: 16 evidence passages verbatim from 4 sources, 13 citations all resolving to stored sources, no invented URLs. The workflow's own reviewer did **not** approve the report (quality 0.4, status `needs_human_review`), only about 17% of paragraphs carried a citation, and all evidence came from one domain. One question on one model is not a benchmark. See [Live Verification](#live-verification) to repeat it.

## Project Layout

This existing **ThinkMesh** folder is the project root. There is no extra nested project folder.

```text
ThinkMesh/
  backend/
    app/
      api/v1/health.py       # Liveness and dependency readiness
      config.py             # Validated server-only environment settings
      database/             # SQLAlchemy engine and declarative base
      schemas/              # Typed contracts: sources, plan, evidence, agents, reports
      agents/               # Planner, researcher, analyst, verifier, writer, reviewer
      llm/                  # Provider-independent LLM interface and OpenAI-compatible adapter
      graph/                # LangGraph, PostgreSQL checkpoints, and workflow CLI
      models/               # Accounts, research records, report artifacts, and events
      services/             # Bounded source collection and deduplication
      tools/                # Search providers, secure retrieval, evidence and citations, CLI
      tasks/                # Celery app, research execution and recovery tasks
      evaluation/           # Report-integrity scoring and live evaluation CLI
      utils/logging.py      # Structured JSON application logs
      main.py               # FastAPI app, lifecycle, CORS, request IDs
    docs/                   # Backend architecture and operational notes
    migrations/             # Alembic domain revisions
    scripts/                # Backend launchers
    tests/                  # Unit and opt-in live infrastructure tests
    pyproject.toml          # Dependencies and development tooling
    uv.lock                 # Reproducible Python resolution
    requirements.txt        # Pinned production export for pip and Docker
    requirements-dev.txt    # Pinned test/development dependencies
    Dockerfile
  frontend/
    src/
      components/           # Connection health and status components
      hooks/                # TanStack Query health polling
      pages/                # Workspace overview and system status
      services/             # Validated HTTP client
      store/                # Persisted, non-sensitive navigation preferences
    public/                 # Local brand asset
    scripts/                # Frontend launchers
    tests/                  # Vitest and Testing Library tests
    package.json
    package-lock.json       # Reproducible JavaScript dependencies
    Dockerfile
    nginx.conf              # SPA routing and same-origin API proxy
  .env.example
  docker-compose.yml        # Six-service local stack
  docker-compose.dev.yml    # Hot-reload override
  docker-compose.prod.yml   # Hardened override for deployment
  .github/workflows/ci.yml  # Lint, tests, frontend build, hardened-stack health
```

Backend code, tools, tests, and documentation stay under `backend/`; frontend equivalents stay under `frontend/`. Only shared configuration and this guide live at the root. Local `.tools/`, virtual environments, build output, and secrets are ignored by Git.

## Technology Choices

- Python 3.12, FastAPI, Pydantic 2/settings, SQLAlchemy 2, psycopg 3, Alembic, HTTPX.
- Tenacity for bounded provider retries; Trafilatura/BeautifulSoup for HTML; pypdf for PDF text; Protego for robots policy parsing.
- PostgreSQL 17 for relational storage; Redis 7 for coordination and Celery 5 background processing.
- Node.js 24 LTS, React 19, TypeScript, Vite, Tailwind CSS 4.
- React Router, TanStack Query, Zustand, Lucide, Zod; Recharts and React Markdown are installed for later phases, not used to invent analytics or reports.
- Pytest/Ruff and Vitest/Testing Library, run by GitHub Actions CI. Playwright browser checks were performed manually during development; there is no committed browser E2E suite.

Exact resolved versions are recorded in the lockfiles. No LLM model or API credential is hardcoded. LangGraph uses the async PostgreSQL checkpointer. The LLM adapter uses HTTPX rather than a vendor SDK.

## Run Everything With Docker

Prerequisite: start **Docker Desktop with Linux containers**, including Docker Compose. The original five-service stack was built and verified healthy on November 18, 2026; the current stack also includes a separate scheduler.

Run from the ThinkMesh root in PowerShell:

```powershell
.\backend\.venv\Scripts\python.exe backend/scripts/setup_env.py
```

This generates independent local secrets and selects unused host ports; an existing `.env` is never overwritten. On this machine it selected PostgreSQL port **5433** because another local service owns 5432. The database and Redis URLs are written consistently with those ports. Never commit `.env` or paste secrets into chat. Alternatively, copy `.env.example` manually, replace password placeholders, and add matching `POSTGRES_PORT`/`REDIS_PORT` settings if the default ports are occupied. Compose always uses internal service ports between containers.

```powershell
docker version
docker compose version
docker compose config --quiet
docker compose up --build --wait
docker compose ps
```

- Workspace: http://localhost:5173
- API liveness: http://localhost:8000/api/v1/health
- API readiness: http://localhost:8000/api/v1/health/ready
- API documentation: http://localhost:8000/docs (development only)

```powershell
docker compose logs -f backend worker
docker compose down
```

`down` retains research storage volumes. Do not use `down --volumes` unless intentionally deleting local data. Changing PostgreSQL credentials after the first initialization requires updating the existing database credentials, not just changing `.env`.

### Hot Reload

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build --wait
```

The frontend and backend reload source changes. Restart the worker after backend task-code changes. This is a local development configuration, not an internet-facing deployment.

Verified on November 18, 2026: all five services start healthy with this override, the frontend is served by Vite's dev server, and its proxy reaches the backend with PostgreSQL and Redis connected. File-change reload itself was not exercised. Switch back to the production-style stack with `docker compose up -d --build --wait`.

## Run Frontend and API Natively on Windows

**On this machine, use Docker for the backend:** Windows Application Control blocks psycopg's binary DLL. Do not disable that policy. The backend, live integration tests, migrations, and worker work in Linux containers. The native instructions below remain applicable on machines whose policy allows the installed dependencies.

The initial setup installed ignored project-local Python 3.12 and Node 24 distributions because neither runtime was available in PATH. On **this machine**, dependencies are already installed. No PowerShell execution-policy changes are necessary:

```powershell
.\backend\scripts\dev.cmd
```

In a second terminal at the project root:

```powershell
.\frontend\scripts\dev.cmd
```

Open http://127.0.0.1:5173. Vite proxies `/api` to `127.0.0.1:8000`, so the browser never needs provider keys or a direct cross-origin connection.

If the frontend port is occupied, Vite selects the next free port and prints its URL. To change the API port, pass `--port 8001` to its batch launcher and set `$env:API_PROXY_TARGET = 'http://127.0.0.1:8001'` in the frontend terminal before launching.

Without Docker/PostgreSQL/Redis, the API still starts and the frontend remains usable as a foundation workspace. Liveness returns 200; readiness returns 503 with `not_configured` (no `.env`) or `unavailable` (configured but unreachable dependencies). This is intentional and is not a successful full-stack infrastructure verification. Research submission needs PostgreSQL, Redis and a worker.

To start only infrastructure after Docker Desktop is available:

```powershell
docker compose up -d --wait postgres redis
```

### Fresh Native Installation

Install Python 3.12 and Node 24 LTS, then run:

```powershell
python -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]"
npm.cmd --prefix frontend ci
```

For locked Python installation, install `uv`, then use `uv sync --directory backend --python 3.12 --extra dev --frozen`. To install pinned runtime-only dependencies with pip, use `pip install -r backend/requirements.txt` inside the virtual environment.

## Tests and Checks

Recommended, including real PostgreSQL and Redis:

```powershell
docker compose --profile test run --build --rm tests
docker compose --profile test run --rm tests ruff check app tests scripts migrations
docker compose --profile test run --rm -e THINKMESH_PROVIDER_SMOKE=1 tests python -m pytest tests/test_research_live.py -q -p no:cacheprovider
```

The test profile adds a disposable test service only when requested; normal startup runs six application services. External smoke tests make real network calls. Crossref, OpenAlex keyless search, and an original Python documentation page have been verified; Tavily's live check skips until its key is configured. Normal tests do not call external search services.

Native checks where system policy allows:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
.\backend\.venv\Scripts\ruff.exe check backend/app backend/tests backend/migrations
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run format:check
```

If Node is only installed locally, make it available in the current terminal before npm commands:

```powershell
$node = Get-ChildItem frontend/.tools -Directory -Filter 'node-v24*-win-x64' | Select-Object -First 1
$env:PATH = "$($node.FullName);$env:PATH"
```

With real PostgreSQL and Redis running and `.env` configured:

```powershell
$env:THINKMESH_INTEGRATION = '1'
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_infrastructure.py -q
Remove-Item Env:THINKMESH_INTEGRATION
.\backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
docker compose exec worker celery -A app.tasks.celery_app:celery_app inspect ping
```

Docker Compose applies domain migrations and initializes LangGraph checkpoint storage before starting FastAPI. Use `docker compose exec -T backend alembic check` to check for schema drift. Alembic manages the domain records, not LangGraph's separately managed tables.

## Research Tools

```powershell
docker compose exec backend python -m app.tools.research_cli "graph neural networks drug discovery" --providers openalex crossref --max-sources 3
```

The CLI stores an actual source manifest under `backend/storage/collections/` via a bind mount. It records source metadata, original extracted text, content hashes, provenance, and retrieval failures. Exit code 2 means no original documents were retrieved; it does not fabricate content or promote search snippets. Source IDs remain stable across repeated collection of the same normalized source. Source storage is temporary local storage, not a database-backed research history.

Tavily requires `TAVILY_API_KEY` in your local `.env`. Wikipedia (`--providers wikipedia`) needs no key: it only discovers article URLs, and the article itself is fetched as the source. Research runs use Wikipedia, OpenAlex and Crossref by default, plus Tavily when a key is set. OpenAlex supports limited keyless search; set optional `OPENALEX_API_KEY` for the provider's larger budget. `RESEARCH_CONTACT_EMAIL` is an optional real contact for Crossref's polite pool. After changing provider settings, recreate backend/worker with `docker compose up -d backend worker`. No provider keys are needed for Crossref or the basic verified OpenAlex smoke check. The LLM is configured separately, below.

### LLM configuration

Set these in your private root `.env` (never in frontend `VITE_` variables, never in chat). Nothing is hardcoded: the model name and credentials come only from the environment.

| Setting | Purpose |
| --- | --- |
| `LLM_PROVIDER` | `openai` (requires a key) or `openai_compatible` (any server speaking the OpenAI Chat Completions API, such as a local Ollama or vLLM; key optional). Empty means not configured. |
| `LLM_MODEL` | Required model identifier. |
| `LLM_API_KEY` | Secret key. Never logged or returned. |
| `LLM_BASE_URL` | Defaults to `https://api.openai.com/v1`. Change it for compatible servers. |
| `EMBEDDING_MODEL` | Only needed for embeddings. |
| `LLM_STRUCTURED_MODE` | `json_schema` (default, strict) or `json_object` for servers without strict schema support. |
| `LLM_TOKEN_LIMIT_PARAM` | `max_completion_tokens` (default) or `max_tokens` for servers that need the older name. |
| `LLM_TEMPERATURE` | Optional; omitted unless set, because some reasoning models reject it. |
| `LLM_INPUT_COST_PER_MILLION`, `LLM_OUTPUT_COST_PER_MILLION` | Optional USD rates; enable cost estimates. Without them cost is reported as unknown, not zero. |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_RETRY_ATTEMPTS` | Per-request timeout, output cap (a draft that exceeds it fails with `llm_output_truncated`), and retries. |
| `AGENT_TIMEOUT_SECONDS`, `RESEARCH_STAGE_TIMEOUT_SECONDS`, `RESEARCH_RUN_TIMEOUT_SECONDS` | Per-agent, per-stage (default 300) and whole-run (default 1200, max 3000) deadlines. Raise them for slow local models. |
| `RESEARCH_MAX_TOKENS` | Run-wide token budget (default 160000). Each call reserves its estimated input plus its output cap and then settles to the usage the provider reports, so a larger `LLM_MAX_OUTPUT_TOKENS` needs more headroom late in a run. |
| `RESEARCH_MAX_ACTIVE_PER_USER` | Most runs one account may have queued or running at once (default 3). |
| `EVIDENCE_MAX_CHUNKS_PER_SOURCE`, `EVIDENCE_MAX_ITEMS_PER_SOURCE` | Extraction size per source (defaults 5 and 8). Each chunk is one model call, so lower them for slow local models. |

### Free option: a local open-source model with Ollama

No account, key, or per-call cost. Install [Ollama](https://ollama.com), then pull a model and give it a context window large enough for evidence prompts (Ollama's default of 2k tokens silently truncates):

```powershell
ollama pull qwen2.5:7b-instruct
"FROM qwen2.5:7b-instruct`nPARAMETER num_ctx 16384`nPARAMETER temperature 0.2" | Set-Content Modelfile.local
ollama create thinkmesh-qwen -f Modelfile.local
```

Then add to `.env` and run `docker compose up -d backend worker`:

```text
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_MODEL=thinkmesh-qwen
LLM_TOKEN_LIMIT_PARAM=max_tokens
LLM_TIMEOUT_SECONDS=600
LLM_MAX_OUTPUT_TOKENS=8192
AGENT_TIMEOUT_SECONDS=900
RESEARCH_STAGE_TIMEOUT_SECONDS=900
RESEARCH_RUN_TIMEOUT_SECONDS=2400
RESEARCH_MAX_TOKENS=1000000
```

A 7B model on a laptop GPU (6 GB) generates about 20 tokens per second, so a quick-depth question takes roughly 6 to 15 minutes. Report quality is lower than hosted frontier models; the integrity checks in [Evaluation](#evaluation) still apply to whatever it writes.

After changing them run `docker compose up -d backend worker`. Check a real provider with `docker compose --profile test run --rm -e THINKMESH_PROVIDER_SMOKE=1 tests python -m pytest tests/test_llm_live.py -q -p no:cacheprovider`; these tests skip until a provider and model are configured and make billable requests.

See [backend/docs/AGENTS.md](backend/docs/AGENTS.md) for the agent design, guarantees, and limits.

See [backend/docs/RESEARCH_ENGINE.md](backend/docs/RESEARCH_ENGINE.md) for security boundaries, configuration limits, file responsibilities, and known limitations.

### Run a Checkpointed Workflow

Run from the ThinkMesh root. `init` sets up checkpoint storage once per database. `start` requires a configured LLM and makes real provider calls. The user ID identifies a local run owner; it is not authentication.

```powershell
docker compose up --build --wait
docker compose exec -T backend python -m app.graph.cli init
$owner = [guid]::NewGuid().ToString()
docker compose exec -T backend python -m app.graph.cli start "Compare stable sorting algorithms" --user-id $owner --depth quick
```

Set `$runId` to the research ID printed by `start` and keep the same `$owner`. `status` and `cancel` can run from a separate terminal. Use `resume` after an interrupted run with the original provider and model settings.

```powershell
docker compose exec -T backend python -m app.graph.cli status $runId --user-id $owner
docker compose exec -T backend python -m app.graph.cli cancel $runId --user-id $owner
docker compose exec -T backend python -m app.graph.cli resume $runId --user-id $owner
docker compose exec -T backend python -m app.graph.cli report $runId --user-id $owner
```

The graph checkpoints each completed stage synchronously. A crash can replay the in-flight stage and repeat its provider calls; finished runs are not replayed. A run with no claims finishes `incomplete`. A draft that fails the evidence or review gate stays `needs_human_review`. The report command prints checkpointed Markdown, not a database report record or export endpoint.

Defaults are two research iterations (one retry), two report revisions, a five-minute stage deadline, and a 20-minute overall deadline that persists across resume. Use `start --help` for overrides. The run-wide token budget reserves capacity using a request estimate and tracks reported usage; it is not a guarantee of billed tokens, especially after interruption or provider retries. Checkpoints contain source text and generated outputs but no API keys. Protect the database and use the CLI locally. On this Windows machine use Docker; host Application Control also blocks LangGraph's native serializer.

### Authenticated Research API

Open http://localhost:8000/docs in development. Register with `POST /api/v1/auth/register`, then log in with `POST /api/v1/auth/login`. Use the returned access token as `Authorization: Bearer ...` for protected endpoints. The API uses Argon2id password hashes and stores token digests only. Tokens are issued in the response body, not cookies. `POST /api/v1/auth/refresh` rotates both tokens; `POST /api/v1/auth/logout` revokes the session. Use HTTPS for any deployment beyond local development.

- `POST /api/v1/research` accepts `query`, optional `title`, and optional research `options`. It returns HTTP 202. Send a stable `Idempotency-Key` header when retrying the submission; reusing the key with a different payload returns HTTP 409.
- `GET /api/v1/research` and `GET /api/v1/research/{id}` show owned jobs. Use `POST /api/v1/research/{id}/cancel` or `/retry`, and `DELETE /api/v1/research/{id}` for stopped jobs.
- Sources, evidence, and agent summaries are under `/api/v1/research/{id}/sources`, `/api/v1/sources/{source_id}/evidence`, and `/api/v1/research/{id}/agents`.
- `GET /api/v1/research/{id}/report` returns the latest attempt's report and stored citation links. `GET /api/v1/reports/{report_id}/export/markdown` and `/export/pdf` download it. Markdown is the original; PDF is a text-first export with limited font coverage.
- `GET /api/v1/research/{id}/events` is an SSE response. Use a fetch-based SSE client so the bearer header is included, and pass the last received event ID as `Last-Event-ID` on reconnect. Events contain status summaries, not prompts or source text.

- `GET /api/v1/research/{id}/conversation` returns the latest 100 owned messages. `POST /api/v1/research/{id}/followup` accepts `question` and a client-generated UUID `request_id` for safe retry. For runs with a saved report, the server searches that attempt's stored evidence and returns up to three exact excerpts with citation links, or an explicit no-evidence response. Matching is keyword-based, not a model-generated synthesis.
- `GET /api/v1/auth/research-settings` exposes the configured provider, model, and output limit to signed-in users. It returns no credentials or provider URL. Configuration remains server-managed.

Jobs and progress are durable in PostgreSQL. A separate `beat` service runs the scheduler that republishes queued work, recovers stale runs and purges expired sign-in sessions; run exactly one `beat` container, while `worker` can be scaled. Each account may have at most `RESEARCH_MAX_ACTIVE_PER_USER` (default 3) runs queued or running at once; further submissions return 429 `research_limit_reached`. A worker restart can repeat the in-flight provider call but will not create another research session or final report. Configure the LLM on the backend and worker before expecting a live report.

```powershell
docker compose --profile test run --build --rm tests
docker compose --profile test run --rm -e THINKMESH_WORKER_SMOKE=1 tests python -m pytest tests/test_research_api.py -q -k real_worker
```

The optional broker smoke test is intended for a local stack with no LLM configured in either the test or worker container.

## Live Verification

This is the one check that needs your credentials. Put `LLM_PROVIDER`, `LLM_MODEL` and `LLM_API_KEY` in `.env` (see [LLM configuration](#llm-configuration)), optionally `TAVILY_API_KEY`, then:

```powershell
docker compose up -d --wait backend worker
docker compose exec -T backend python -m app.evaluation.cli --only sorting-stability --output /tmp/eval.json
```

The tool signs in, submits the question through the real API, waits for the worker, and then checks the saved result. It makes billable model calls and real web requests. Exit code 0 means every selected report passed; 2 means a job failed or a check did not pass. Without a configured model it reports `llm_not_configured` and exits 2; it never invents a result. To use an existing account (so you can inspect the runs in the browser), pass `-e THINKMESH_EVAL_EMAIL=... -e THINKMESH_EVAL_PASSWORD=...` to `docker compose exec`; Compose does not forward these from `.env`. Otherwise it registers a throwaway `eval-*@example.com` account.

Then open http://localhost:5173, sign in, and run a question from **New research**.

## Evaluation

`app/evaluation/metrics.py` scores a finished report against its stored sources. Hard checks (any failure marks the question failed):

- The report contains citations, and every `[S#]` marker resolves to a stored citation for a stored source.
- Every URL in the report is the URL of a stored source.
- Every saved evidence passage appears verbatim in its source's original text.
- The run stored at least one evidence passage.

Reported but not gated: the share of substantive paragraphs carrying a citation, the number of distinct source domains, and the counts of verifier assessments (supported, partially supported, contradicted, and so on). These are integrity measures, not judgments of whether the prose is insightful or the sources are good. The default questions are in `app/evaluation/questions.json`; pass `--questions` with your own file of `{id, query, options}` objects.

## Production Deployment

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build --wait
```

The override sets `ENVIRONMENT=production` (API docs are disabled), stops publishing the database, Redis and API ports to the host, runs the API, worker and scheduler with a read-only root filesystem, no added privileges and no Linux capabilities, and caps CPU and memory. Container logs are rotated in every configuration. Only the frontend port is published, bound to `127.0.0.1`.

Before exposing it:

- Put a TLS-terminating reverse proxy or load balancer in front of the frontend port, and set `FRONTEND_URL` in `.env` to the public `https` origin. Tokens travel in headers, so plain HTTP is not acceptable outside local use.
- Generate fresh secrets (`backend/scripts/setup_env.py` on a new `.env`) and never reuse development values.
- Back up the `postgres_data` volume. Research content and checkpoints live there.
- Keep a single `beat` container. Workers can be scaled with `--scale worker=N`.
- The API trusts `X-Forwarded-For` only from loopback and private networks (`FORWARDED_ALLOW_IPS`), so sign-in rate limits apply per client. If your TLS proxy is on a public address, add it to `FORWARDED_ALLOW_IPS` and have it set `X-Forwarded-For` and `X-Forwarded-Proto`.
- Registration is open. Restrict it at the proxy or network layer if the deployment is not public.

The override and its hardening were started and checked locally (all services healthy, readiness through the proxy, docs disabled). It has not been load-tested or run on a cloud host.

## Verification Status

- Phases 7 and 8: 230 backend tests pass in Docker (7 opt-in live tests skipped), including a scripted worker run through the real API scored by the evaluation module. Ruff check and format check pass. The hardened Compose stack started healthy and served readiness through the proxy.
- Live run (2026-11-30): one `sorting-stability` question through Groq's free tier with `openai/gpt-oss-120b` took about 7 minutes, passed every integrity check, and ended `needs_human_review` after the maximum two revisions. The free plan's 8,000 tokens-per-minute limit paces runs; ThinkMesh waits for the provider's `Retry-After`. Not verified: Tavily, other providers, other questions, or report quality beyond these integrity measures.

- Verified: production frontend/backend Docker builds and all five healthy services.
- Verified: actual PostgreSQL/Redis readiness, Celery worker registration, online domain migrations, and Alembic schema check.
- Backend coverage includes provider normalization, missing metadata, bounded retries, original-content extraction, robots precedence, DNS rebinding, redirect safety, cancellation, budgets, and deduplication.
- Verified live: Crossref search, OpenAlex anonymous search, and original HTML extraction with TLS/robots checks.
- Tavily: implemented and mocked tests pass; live use is unverified without a key.
- Frontend: 6 tests and production build passed in Phase 1. Phase 2 review changed only the container proxy: `frontend/nginx.conf` now re-resolves the backend through Docker DNS, so recreating the backend no longer leaves the UI returning 502 until the frontend is restarted. Verified by recreating the backend while the frontend ran. Earlier browser checks covered desktop/mobile layout, navigation, refresh, and local logo loading.
- Frontend dev-dependency audit: production dependencies have 0 known vulnerabilities. Six advisories remain in build tooling (Vite/Vitest) through `picomatch@4.0.7`, which has no patched release yet; they do not ship to users. npm's suggested fix downgrades Vite and Vitest across major versions and should not be applied.
- Host limitation: native psycopg import is blocked by Windows Application Control; use the verified Docker backend/test commands.
- Phase 4: 206 backend tests pass in Docker. Workflow tests cover agent sequencing, research and revision limits, evidence gates, deadlines, token budgeting, duplicate-run locks, cancellation from a separate PostgreSQL session, and resume through a fresh PostgreSQL connection. Six opt-in provider tests were skipped.
- **Not verified:** other LLM providers and models, Tavily, and report quality beyond the integrity checks. Only the Groq free tier with `openai/gpt-oss-120b` was run live, on one question. A local 7B Ollama model was also tried and was too slow and unreliable for the full pipeline (it wrote runaway, truncated report JSON).

## Phase Order

1. Foundation: verified with all five Docker services healthy.
2. Research engine: implemented; live Tavily verification pending a key.
3. Agents: implemented and tested with mocked LLM output; live model verification pending a configured provider.
4. Orchestration: implemented; verified with scripted models and real PostgreSQL.
5. Database/API: domain migrations, authentication, persistent Celery jobs, SSE, owner-scoped artifacts and report exports.
6. Frontend: authenticated research workspace, live activity, source and evidence explorer, report viewer and downloads, extractive follow-up, and local research defaults.
7. Integration: worker-to-API-to-export path tested end to end with scripted models; a live-model run uses the evaluation tool and is pending your key.
8. Evaluation/production: integrity scoring tool, hardened Compose override, CI workflow, deployment notes.