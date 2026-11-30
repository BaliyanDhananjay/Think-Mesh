import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import App from '../src/App'
import { session, useAccount } from '../src/hooks/useSession'
import { useWorkspace } from '../src/store/workspace'

afterEach(() => {
  session.clear()
  useAccount.setState({ user: null })
  useWorkspace.getState().setResearchDefaults('standard', null)
  vi.unstubAllGlobals()
})

function renderApp(path = '/') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

it('shows connection failures and sends guests to sign-in for research creation', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
  renderApp()
  expect(
    screen.getByRole('heading', { name: 'Research overview.' }),
  ).toBeInTheDocument()
  expect(
    screen.getByText('Sign in to access your research sessions.'),
  ).toBeInTheDocument()
  expect(await screen.findAllByText('Offline')).toHaveLength(3)
  fireEvent.click(
    within(screen.getByRole('main')).getByRole('link', {
      name: 'New research',
    }),
  )
  expect(screen.getByRole('heading', { name: 'Sign in.' })).toBeInTheDocument()
})

const account = {
  id: '03e840bf-de6e-4e07-b541-8a41c95b8f6a',
  email: 'reader@example.com',
  created_at: '2026-11-22T10:00:00Z',
}
const job = {
  id: '3761c34e-052b-4c6c-96d0-d3ab81843789',
  title: 'Sorting benchmarks',
  research_query: 'Compare stable sorting',
  research_options: { depth: 'quick', source_preferences: ['academic'] },
  status: 'completed',
  attempt: 1,
  source_count: 1,
  evidence_count: 1,
  token_usage: { total_tokens: 25 },
  created_at: account.created_at,
  completed_at: account.created_at,
}
const source = {
  id: '34d0e0cc-695b-4ebc-a4f4-80858d3e9627',
  source_key: 'stored-source',
  title: 'Benchmark source',
  url: 'https://example.com/paper',
  source_type: 'academic',
  retrieval_status: 'retrieved',
  provenance: {},
}
const evidence = {
  id: '53ff98f6-3c9d-49cd-8072-dff3747d205b',
  evidence_key: 'E1',
  source_id: source.id,
  claim_text: 'A stored claim',
  supporting_passage: 'Verbatim evidence paragraph.',
}

it('signs in, submits with an idempotency key, and renders the queued result', async () => {
  const fetcher = vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith('/auth/login'))
      return Response.json({
        access_token: 'access',
        refresh_token: 'refresh',
        expires_in: 900,
      })
    if (url.endsWith('/auth/me')) return Response.json(account)
    if (url.endsWith('/research') && init.method === 'POST') {
      const headers = new Headers(init.headers)
      expect(headers.get('Authorization')).toBe('Bearer access')
      expect(headers.get('Idempotency-Key')).toMatch(/^[\da-f-]{36}$/)
      expect(JSON.parse(String(init.body))).toMatchObject({
        query: 'Compare stable sorting',
        options: { depth: 'quick', max_sources: 4 },
      })
    }
    if (url.endsWith('/agents')) return Response.json([])
    if (url.endsWith('/events'))
      return new Response('', {
        headers: { 'Content-Type': 'text/event-stream' },
      })
    return Response.json({ ...job, status: 'queued', completed_at: null })
  })
  vi.stubGlobal('fetch', fetcher)
  renderApp('/research/new')
  fireEvent.change(screen.getByLabelText('Email'), {
    target: { value: account.email },
  })
  fireEvent.change(screen.getByLabelText('Password'), {
    target: { value: 'test-password-value' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  fireEvent.change(await screen.findByLabelText('Research question'), {
    target: { value: job.research_query },
  })
  fireEvent.click(screen.getByRole('radio', { name: 'Quick overview' }))
  fireEvent.change(screen.getByLabelText('Maximum sources'), {
    target: { value: '4' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Start research' }))
  expect(
    await screen.findByRole('heading', { name: job.title }),
  ).toBeInTheDocument()
  expect(screen.getByText('Queued')).toBeInTheDocument()
})

it('navigates from an inline citation to the stored evidence passage', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      if (url.endsWith('/report'))
        return Response.json({
          id: job.id,
          title: job.title,
          content_markdown: '## Findings\n\nA result [S1].',
          status: 'approved',
          quality_score: 0.9,
          citations: [
            {
              citation_key: 'S1',
              source_id: source.id,
              evidence_id: evidence.id,
            },
          ],
        })
      if (url.endsWith('/evidence')) return Response.json([evidence])
      if (url.endsWith('/sources')) return Response.json([source])
      if (url.endsWith(source.id)) return Response.json(source)
      return Response.json(job)
    }),
  )
  useAccount.setState({ user: account })
  vi.spyOn(session, 'json').mockImplementation(async (path) =>
    (await fetch(path)).json(),
  )
  try {
    renderApp(`/research/${job.id}?view=report`)
    fireEvent.click(
      await screen.findByRole('link', { name: 'Inspect citation S1' }),
    )
    expect(
      await screen.findByText(evidence.supporting_passage),
    ).toBeInTheDocument()
  } finally {
    vi.restoreAllMocks()
  }
})

it('renders healthy API and missing infrastructure from actual API response shapes', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((url: string) =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            status: url.endsWith('/ready') ? 'degraded' : 'ok',
            service: 'ThinkMesh API',
            version: '0.1.0',
            checks: url.endsWith('/ready')
              ? {
                  api: 'ok',
                  postgresql: 'not_configured',
                  redis: 'not_configured',
                }
              : { api: 'ok' },
          }),
          { status: url.endsWith('/ready') ? 503 : 200 },
        ),
      ),
    ),
  )
  renderApp('/system')
  expect(await screen.findByText('Connected')).toBeInTheDocument()
  expect(await screen.findAllByText('Not configured')).toHaveLength(2)
  expect(screen.getByText('Dependencies need attention')).toBeInTheDocument()
})

it('sends a follow-up, links the saved quote, and restores conversation history', async () => {
  const citation = {
    source_id: source.id,
    evidence_id: evidence.id,
    source_title: source.title,
    passage: evidence.supporting_passage,
  }
  const question = {
    id: 'question-row',
    role: 'user',
    content: 'What did the benchmark find?',
    citations: [],
  }
  const answer = {
    id: 'answer-row',
    role: 'assistant',
    content: 'Relevant passages from this research:',
    citations: [citation],
  }
  let history: unknown[] = []
  useAccount.setState({ user: account })
  vi.spyOn(session, 'json').mockImplementation(async (path, init) => {
    if (path.endsWith('/conversation')) return history as never
    if (path.endsWith('/followup')) {
      expect(JSON.parse(String(init?.body))).toEqual({
        question: question.content,
        request_id: expect.any(String),
      })
      history = [question, answer]
      return { question, answer } as never
    }
    if (path.endsWith('/sources')) return [source] as never
    if (path.endsWith('/evidence')) return [evidence] as never
    if (path.endsWith(source.id)) return source as never
    return job as never
  })
  renderApp(`/research/${job.id}?view=follow-up`)
  expect(
    await screen.findByText('No follow-up questions yet.'),
  ).toBeInTheDocument()
  fireEvent.change(screen.getByRole('textbox', { name: 'Question' }), {
    target: { value: question.content },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Ask a question' }))
  fireEvent.click(
    await screen.findByRole('link', { name: '1. Benchmark source' }),
  )
  expect(await screen.findByText(evidence.claim_text)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Follow-up' }))
  expect(await screen.findByText(question.content)).toBeInTheDocument()
})

it('uses saved research defaults in the creation form', async () => {
  useAccount.setState({ user: account })
  renderApp('/settings')
  fireEvent.change(screen.getByLabelText('Default depth'), {
    target: { value: 'deep' },
  })
  fireEvent.change(screen.getByLabelText('Default source budget'), {
    target: { value: '12' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save defaults' }))
  expect(screen.getByRole('status')).toHaveTextContent(
    'Research defaults saved',
  )
  fireEvent.click(screen.getByRole('link', { name: 'New research' }))
  expect(
    await screen.findByRole('radio', { name: 'Deep research' }),
  ).toBeChecked()
  expect(screen.getByLabelText('Maximum sources')).toHaveValue(12)
})

it('provides a recovery link for unknown pages', () => {
  vi.stubGlobal('fetch', vi.fn())
  renderApp('/missing')
  expect(
    screen.getByRole('heading', { name: 'Page not found.' }),
  ).toBeInTheDocument()
  expect(
    screen.getByRole('link', { name: /Back to workspace/ }),
  ).toHaveAttribute('href', '/')
})
