import { z } from 'zod'
import { apiBase } from './api'

export type Account = { id: string; email: string; created_at: string }
export type Depth = 'quick' | 'standard' | 'deep'
export type Options = {
  depth: Depth
  domain?: string
  date_from?: string
  date_to?: string
  source_preferences: ('academic' | 'web')[]
  max_sources?: number
}
export type JobStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'incomplete'
  | 'needs_human_review'
  | 'failed'
  | 'cancelled'
export type Job = {
  id: string
  title: string
  research_query: string
  research_options: Options
  status: JobStatus
  attempt: number
  cancel_requested: boolean
  error_code: string | null
  source_count: number
  evidence_count: number
  token_usage: Record<string, number>
  created_at: string
  updated_at: string
  completed_at: string | null
}
export type Source = {
  id: string
  source_key: string
  title: string | null
  url: string
  publisher: string | null
  author: string | null
  publication_date: string | null
  source_type: string
  retrieval_status: string
  retrieved_at: string | null
  content_hash: string | null
}
export type SourceDetail = Source & {
  extracted_content: string | null
  provenance: { error_code?: string | null; providers?: string[] }
}
export type Evidence = {
  id: string
  evidence_key: string
  source_id: string
  claim_text: string
  supporting_passage: string
  page_number: number | null
  section_heading: string | null
  extraction_metadata?: { assessments?: Assessment[] }
}
export type EvidenceLink = { source_id: string; evidence_id: string }
export type Assessment = {
  claim_id: string
  claim_text: string
  status: string
  explanation: string
  relationship: 'supports' | 'contradicts'
  citation_mismatch: boolean
  opposing_evidence: EvidenceLink[]
}
export type ConversationMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  created_at: string
  citations: (EvidenceLink & { source_title: string | null; passage: string })[]
}
export type FollowupTurn = {
  question: ConversationMessage
  answer: ConversationMessage
}
export type Execution = {
  id: string
  sequence: number
  agent_name: string
  execution_status: string
  duration_ms: number
  started_at: string
  completed_at: string
  error_message: string | null
}
export type Citation = {
  citation_key: string
  source_id: string
  evidence_id: string | null
  claim_id: string | null
}
export type Report = {
  id: string
  title: string
  content_markdown: string
  status: string
  quality_score: number | null
  citations: Citation[]
}

const tokenSchema = z.object({
  access_token: z.string().min(1),
  refresh_token: z.string().min(1),
  expires_in: z.number().nonnegative(),
})
type Tokens = z.infer<typeof tokenSchema>
const accountSchema = z.object({
  id: z.uuid(),
  // The server validates addresses; a stricter client pattern would lock valid accounts out.
  email: z.string().min(1),
  created_at: z.string(),
})

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
  ) {
    super(code)
  }
}

export async function request(
  path: string,
  init: RequestInit = {},
  token?: string,
  stream = false,
) {
  const headers = new Headers(init.headers)
  headers.set('Accept', stream ? 'text/event-stream' : 'application/json')
  if (init.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const timeout = AbortSignal.timeout(15_000)
  const signal = stream
    ? init.signal
    : init.signal
      ? AbortSignal.any([init.signal, timeout])
      : timeout
  const response = await fetch(`${apiBase}${path}`, {
    ...init,
    headers,
    signal,
    cache: 'no-store',
    redirect: 'error',
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    throw new ApiError(
      response.status,
      typeof payload?.detail === 'string' ? payload.detail : '',
    )
  }
  return response
}

export function post(body?: unknown): RequestInit {
  return {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  }
}

export function credentials(email: string, password: string) {
  return post({ email: email.trim(), password })
}

export function createSession(expired: () => void) {
  let tokens: Tokens | undefined
  let refreshing: Promise<void> | undefined
  let generation = 0

  function clear() {
    generation++
    tokens = undefined
    refreshing = undefined
  }

  function refresh() {
    if (refreshing) return refreshing
    if (!tokens) throw new ApiError(401, 'invalid_credentials')
    const current = generation
    const operation = request(
      '/auth/refresh',
      post({ refresh_token: tokens.refresh_token }),
    )
      .then(async (response) => {
        const next = tokenSchema.parse(await response.json())
        if (current !== generation)
          throw new ApiError(401, 'invalid_credentials')
        tokens = next
      })
      .catch((error: unknown) => {
        if (
          current === generation &&
          error instanceof ApiError &&
          error.status === 401
        ) {
          clear()
          expired()
        }
        throw error
      })
      .finally(() => {
        if (refreshing === operation) refreshing = undefined
      })
    refreshing = operation
    return operation
  }

  async function authorized(
    path: string,
    init: RequestInit = {},
    stream = false,
  ) {
    const access = tokens?.access_token
    const current = generation
    if (!access) throw new ApiError(401, 'invalid_credentials')
    try {
      return await request(path, init, access, stream)
    } catch (error) {
      if (
        !(error instanceof ApiError) ||
        error.status !== 401 ||
        current !== generation
      )
        throw error
      if (access === tokens?.access_token) await refresh()
      if (!tokens || current !== generation)
        throw new ApiError(401, 'invalid_credentials')
      return request(path, init, tokens.access_token, stream)
    }
  }

  return {
    clear,
    async login(email: string, password: string): Promise<Account> {
      const response = await request(
        '/auth/login',
        credentials(email, password),
      )
      const next = tokenSchema.parse(await response.json())
      const profile = await request('/auth/me', {}, next.access_token)
      const user = accountSchema.parse(await profile.json())
      clear()
      tokens = next
      return user
    },
    async logout() {
      try {
        await authorized('/auth/logout', post())
      } finally {
        clear()
      }
    },
    authorized,
    async json<Result>(path: string, init?: RequestInit): Promise<Result> {
      const response = await authorized(path, init)
      return response.json() as Promise<Result>
    },
  }
}

const messages: Record<string, string> = {
  invalid_credentials:
    'Sign-in credentials are invalid or the session has expired.',
  account_exists: 'An account with that email already exists.',
  auth_rate_limited: 'Too many attempts. Wait a minute and try again.',
  auth_temporarily_unavailable: 'Sign-in is temporarily unavailable.',
  database_unavailable:
    'The service is temporarily unavailable. Try again shortly.',
  llm_not_configured: 'No language model is configured on the server.',
  llm_model_not_configured: 'No language model is selected on the server.',
  llm_api_key_not_configured:
    'The language model needs an API key on the server.',
  research_active: 'Cancel the run and wait for it to stop before deleting it.',
  research_not_retriable: 'This run cannot be retried again.',
  research_limit_reached:
    'You already have the maximum number of runs in progress. Wait for one to finish or cancel it.',
  research_report_required:
    'A saved report is required for follow-up questions.',
  workflow_stage_timeout: 'A research stage timed out.',
  workflow_deadline_exceeded: 'The research run exceeded its time limit.',
  workflow_token_budget_exhausted: 'The research run reached its token limit.',
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (messages[error.code]) return messages[error.code]
    if (error.status === 404) return 'This item is not available.'
    if (error.status === 422) return 'Check the form values and try again.'
  }
  return 'The request could not be completed. Try again.'
}

export function isActive(status?: JobStatus) {
  return status === 'queued' || status === 'running'
}

export function displayName(value: string) {
  return value
    .replace(/[_.]/g, ' ')
    .replace(/^./, (first) => first.toUpperCase())
}

export function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}
