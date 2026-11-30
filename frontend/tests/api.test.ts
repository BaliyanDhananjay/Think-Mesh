import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchHealth } from '../src/services/api'

afterEach(() => vi.unstubAllGlobals())

describe('health client', () => {
  it('accepts a real degraded readiness response without fabricating connectivity', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'degraded',
            service: 'ThinkMesh API',
            version: '0.1.0',
            checks: { postgresql: 'not_configured', redis: 'unavailable' },
          }),
          { status: 503 },
        ),
      ),
    )
    const result = await fetchHealth(true)
    expect(result.checks.postgresql).toBe('not_configured')
    expect(result.checks.redis).toBe('unavailable')
  })

  it('rejects invalid provider data', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify({ status: 'invented' })),
        ),
    )
    await expect(fetchHealth(false)).rejects.toThrow()
  })

  it('does not silently accept an API error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('', { status: 500 })),
    )
    await expect(fetchHealth(false)).rejects.toThrow(
      'The API could not be reached.',
    )
  })
})
