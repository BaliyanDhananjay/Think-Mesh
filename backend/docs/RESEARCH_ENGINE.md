# Research Engine (Phase 2)

## Scope

This is a real source-discovery and original-document collection engine, not a single-LLM chatbot. It contains no LLM calls, research-job API, factual support assessments, atomic evidence claims, or reports. Those components follow in later phases. The existing frontend is not yet connected to research submission.

## Responsibilities

- `app/schemas/sources.py`: validated search requests/results, extracted documents, source provenance and collection budgets.
- `app/tools/search/base.py`: replaceable provider contract (`search`, `get_provider_name`, `health_check`), timeouts, bounded exponential retries, sanitized errors.
- `app/tools/search/web_search.py`: Tavily bearer-auth search, with generated answers and raw content disabled. Snippets remain discovery metadata.
- `app/tools/search/openalex.py`: OpenAlex works search, original/open-access landing-page preference, DOI normalization, optional bearer key.
- `app/tools/search/crossref.py`: Crossref bibliographic queries, actual contributor metadata, DOI resolution, partial-date precision preservation. A year-only date is not turned into an invented January 1 publication date.
- `app/tools/search/factory.py`: explicit provider allowlist; no model-supplied endpoint or arbitrary tool execution.
- `app/tools/retrieval/normalizer.py`: URL validation/canonicalization and DOI normalization.
- `app/tools/retrieval/fetcher.py`: bounded original-document retrieval with network restrictions and publisher policy checks.
- `app/tools/retrieval/extractor.py`: local HTML/text/PDF parsing only, with no network fetches or JavaScript execution.
- `app/services/source_service.py`: hard search/source budgets, provenance tracking, stable source IDs, URL/DOI deduplication, original-content hash duplicates, explicit failure statuses.
- `app/tools/research_cli.py`: callable collection workflow and a local JSON manifest, not a research report.

## Execution

Run from the ThinkMesh root with the stack running:

```powershell
docker compose exec backend python -m app.tools.research_cli "graph neural networks drug discovery" --providers openalex crossref --max-sources 3
```

Documents and metadata are written together as a source-collection manifest under `backend/storage/collections/`. That directory is excluded from Git. The command returns 0 if at least one original document was retrieved, otherwise 2. Blocked/inaccessible publishers are expected: a DOI or search result does not guarantee open full text. Failed sources retain a sanitized reason, never an invented passage.

The source service accepts multiple search queries programmatically. `CollectionOptions` bounds sources (default 8, max 50), queries (default 5), results per query (default 5, max 20), and logical provider requests (default 12). Each request has a separate bounded transport-retry limit. Collection is currently sequential to bound provider load and keep per-site policy enforcement clear. Cancellation propagates; no cancellation exception is converted into success.

## Configuration

Set values in the private root `.env` on your own machine. Never paste secrets into chat or put them in frontend `VITE_` variables.

| Setting | Purpose |
| --- | --- |
| `TAVILY_API_KEY` | Required for Tavily web search. Missing key yields `provider_not_configured`. |
| `OPENALEX_API_KEY` | Optional verified OpenAlex key. Small anonymous searches work within OpenAlex's keyless limits. |
| `RESEARCH_CONTACT_EMAIL` | Optional real contact address sent to Crossref; never fabricated. |
| `PROVIDER_TIMEOUT_SECONDS` | Per-attempt timeout, default 15 seconds. |
| `PROVIDER_RETRY_ATTEMPTS` | Maximum attempts for transient network/5xx failures, default 3. |
| `RETRIEVAL_TIMEOUT_SECONDS` | Overall document retrieval deadline, default 30 seconds. |
| `RETRIEVAL_MAX_BYTES` | Streamed body cap, default 5,000,000 bytes. |
| `RETRIEVAL_MAX_REDIRECTS` | Maximum document/robots redirects, default 5. |
| `RETRIEVAL_MAX_PDF_PAGES` | Maximum PDF page count, default 100. |
| `RETRIEVAL_MIN_INTERVAL_SECONDS` | Minimum per-host interval between separate fetches, default 1 second; longer robots delays are respected. |
| `RETRIEVAL_MAX_CRAWL_DELAY_SECONDS` | Longest robots crawl delay or request rate the engine will wait for, default 60 seconds. Longer values are refused as `robots_crawl_delay_too_long`. |

The Compose file passes provider keys and contact settings to server containers. Other limits retain validated defaults unless supplied as service environment overrides. For native research-only commands, Pydantic reads all the above from `.env`.

401/403 errors are not retried. Rate limits return a sanitized failure without immediate retries that could violate `Retry-After` or consume more quota. `health_check()` performs an actual one-result search and can consume provider credits; it is not called by the infrastructure health endpoint.

## Retrieval Security

- Only HTTP(S) on the matching default port is allowed. Embedded credentials, control characters, ambiguous hosts, unsupported schemes, and nonstandard ports are rejected.
- Every resolved address must be public unicast. Loopback, private, link-local, metadata, multicast, reserved and IPv6 translation/tunnel destinations are rejected. Mixed safe/unsafe DNS answers are rejected.
- The socket target is a previously validated numeric IP. The original host is retained in HTTP `Host` and TLS SNI/certificate verification. This avoids a validation/connection DNS-rebinding gap.
- DNS is rechecked before requests; every document redirect and robots redirect is revalidated. HTTPS downgrade redirects and cross-origin robots redirects are denied.
- Proxy environment variables are ignored; there are no cookies, credentials, JavaScript, downloaded-code execution, unrestricted tools, or authentication/paywall bypasses.
- Protego parses robots rules with specific-path precedence and wildcard support. Crawl delays and request rates are respected per host, measured between separate document fetches. Fetching `robots.txt` and following a same-host redirect do not count as a new visit. Time spent waiting for politeness does not consume `RETRIEVAL_TIMEOUT_SECONDS`, which bounds network and extraction work only. This matters for sites such as arXiv, which declares a 15 second delay. Restricted visit windows are conservatively blocked. Robots 404 means no policy file; denied/unavailable policy responses fail closed.
- Addresses are tried IPv4 first, with IPv6 as a fallback, after every address has passed validation.
- Bodies are streamed and size-limited; compressed responses are rejected to avoid decompression bombs. Documents carry original byte hashes, extracted text, retrieval time, and PDF page numbers when available.
- HTML script/style/iframe content is removed before extraction. `noai` publisher restrictions are honored. Retrieved text remains untrusted data; later agents must isolate it from their instructions.

No URL-fetch API is exposed in Phase 2. Keep the application loopback-bound until authentication, authorization, rate limiting, and the remaining application controls are implemented.

## Limitations

Image-only PDFs are not OCRed. Malformed, encrypted, oversized, empty, unsupported and inaccessible documents are recorded as failures. Extraction has a bounded input/page budget and an asynchronous overall deadline; Python thread cancellation does not forcibly kill an already-running parser. Stronger process-level CPU/memory isolation is required for hostile public document ingestion before production exposure.

Source metadata can be incomplete or inaccurate at the provider; missing values stay null. A single malformed record in a provider response is skipped rather than discarding the other results; a response that is not shaped like a result list at all is rejected as `provider_invalid_response`. PDFs served as `application/octet-stream` or without a content type are recognised by their `%PDF-` signature. Snippets, abstracts, generated summaries, and metadata records alone are not original evidence. The collector stores text for later passage extraction; it does not assert that every source text supports a factual claim. Database-backed source/task associations, evidence objects, immutable execution metadata, claim verification and citation mapping are later-phase work.

Source IDs are deterministic hashes of normalized DOI (when present) or URL. Tracking parameters and fragments are ignored for URL deduplication; meaningful query parameters are retained. Content duplicates keep a reference to the original collected source. Manifests do not yet implement database-level uniqueness or user isolation and must remain local development data.

## Tests

```powershell
docker compose --profile test run --build --rm tests
docker compose --profile test run --rm tests ruff check app tests scripts migrations
docker compose --profile test run --rm -e THINKMESH_PROVIDER_SMOKE=1 tests python -m pytest tests/test_research_live.py -q -p no:cacheprovider
```

Normal tests use mocked external provider responses and HTTP transports, plus the real internal PostgreSQL/Redis readiness test. They cover missing keys, provider normalization/outages/retries, partial dates, URL validation, IP pinning, DNS rebinding, cookies, redirect SSRF, robots precedence, content limits, timeout/cancellation, extraction, deduplication, budgets, missing metadata, and refusal to promote snippets to original evidence.

Live smoke tests make actual Crossref/OpenAlex requests and retrieve a public Python documentation page. Those checks have passed. Tavily's live check is skipped until configured and must not be described as verified. No paid provider request is made just to render the frontend or check infrastructure readiness.