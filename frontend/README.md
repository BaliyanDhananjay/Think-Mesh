# ThinkMesh Frontend

React/TypeScript workspace built with Vite and Tailwind 4. See the project-root README for installation and startup.

## Implemented

- `/`: research overview with real history and the infrastructure panel.
- `/sign-in` and `/register`: account access with in-memory tokens and automatic refresh. A browser reload requires signing in again.
- `/research` and `/research/new`: paginated history and validated job submission.
- `/research/:id`: activity, sources, evidence, cited follow-up, Markdown reports, and authenticated Markdown/PDF downloads. Live activity uses bearer-authenticated SSE with polling fallback.
- `/settings`: profile, device-local depth/source-budget defaults, and sign-out.
- `/system`: real API/PostgreSQL/Redis connection health and refresh.
- Only navigation and research defaults persist locally; account tokens do not.
- Typed API contracts, Zod validation for auth, health, and progress, and TanStack Query polling.
- Local fonts and brand asset, accessible navigation, focus states, reduced-motion support.
- Vitest tests for HTTP errors, readiness responses, unavailable services, and routing.

Research creation uses the actual backend. Without a configured model, submitted runs show the worker's failure state. For saved reports, follow-up matches questions to stored evidence and returns exact excerpts with citation links instead of generating new claims. The evidence view displays saved verification assessments and links to opposing passages when those records exist. Older runs do not have these assessments. Language model configuration remains on the server; Settings only displays the selected model and limits.

## Commands

From the project root, on Windows:

```powershell
.\frontend\scripts\dev.cmd
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run format:check
```

The batch launcher detects the project-local Node installation. For other npm commands, add that installation to the current PATH as described in the root README, or install Node 24 LTS system-wide.

## API Contract

`VITE_API_BASE_URL` defaults to `/api/v1`. The dev proxy uses `http://127.0.0.1:8000` unless `API_PROXY_TARGET` is set in the Vite process environment. Container Nginx forwards `/api/` to the backend. Readiness HTTP 503 with a valid health body is a degraded state, not a transport failure.

Never prefix secrets with `VITE_`: those values are public build-time configuration. LLM and search keys must remain backend-only. Keep browser requests to the application API, not external provider APIs.

Only actual API responses drive job status, activity, counts, and report availability. Report rendering skips raw HTML and remote images and links known citation keys to stored evidence.