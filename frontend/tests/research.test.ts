import { afterEach, expect, it, vi } from 'vitest'
import { createSession } from '../src/services/research'
import { readEvents } from '../src/hooks/useResearchEvents'

const account = {
  id: '03e840bf-de6e-4e07-b541-8a41c95b8f6a',
  email: 'reader@example.com',
  created_at: '2026-11-22',
}
const pair = (token: string) => ({
  access_token: token,
  refresh_token: `refresh-${token}`,
  expires_in: 900,
})
const json = (value: unknown, status = 200) => Response.json(value, { status })

afterEach(() => vi.unstubAllGlobals())

it('decodes progress frames split between chunks and ignores heartbeats', async () => {
  const event = {
    id: 18,
    attempt: 1,
    event_type: 'planner.started',
    created_at: '2026-11-22',
    summary: { stage: 'create_research_plan' },
  }
  const wire = `: heartbeat\r\n\r\nid: 18\r\ndata: ${JSON.stringify(event)}\r\n\r\n`
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder()
      for (let index = 0; index < wire.length; index += 7)
        controller.enqueue(encoder.encode(wire.slice(index, index + 7)))
      controller.close()
    },
  })
  const receive = vi.fn()
  await readEvents(stream, receive)
  expect(receive).toHaveBeenCalledExactlyOnceWith(event)
})

it('shares one refresh across concurrent requests and replays them with the rotated token', async () => {
  let refreshes = 0
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      const auth = new Headers(init.headers).get('Authorization')
      if (url.endsWith('/auth/login')) return json(pair('old'))
      if (url.endsWith('/auth/me')) return json(account)
      if (url.endsWith('/auth/refresh')) {
        expect(auth).toBeNull()
        expect(JSON.parse(init.body as string)).toEqual({
          refresh_token: 'refresh-old',
        })
        refreshes++
        return json(pair('new'))
      }
      return auth === 'Bearer new' ? json([]) : json({}, 401)
    }),
  )
  const session = createSession(vi.fn())
  await session.login(account.email, 'unused-test-password')
  expect(
    await Promise.all([session.json('/research'), session.json('/research')]),
  ).toEqual([[], []])
  expect(refreshes).toBe(1)
})

it('clears local authentication when the refresh token is rejected', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      if (url.endsWith('/auth/login')) return json(pair('old'))
      if (url.endsWith('/auth/me')) return json(account)
      return json({}, 401)
    }),
  )
  const expired = vi.fn()
  const session = createSession(expired)
  await session.login(account.email, 'unused-test-password')
  await expect(session.authorized('/research')).rejects.toMatchObject({
    status: 401,
  })
  await expect(session.authorized('/research')).rejects.toMatchObject({
    status: 401,
  })
  expect(expired).toHaveBeenCalledOnce()
})
