import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useEffectEvent, useState } from 'react'
import { z } from 'zod'
import { session } from './useSession'

const eventSchema = z.object({
  id: z.number().int().positive(),
  attempt: z.number().int(),
  event_type: z.string(),
  created_at: z.string(),
  summary: z.object({
    stage: z.string().optional(),
    status: z.string().optional(),
  }),
})
type Progress = z.infer<typeof eventSchema>

export async function readEvents(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: Progress) => void,
) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return
      pending += decoder.decode(value, { stream: true })
      let separator = /\r?\n\r?\n/.exec(pending)
      while (separator) {
        const frame = pending.slice(0, separator.index)
        pending = pending.slice(separator.index + separator[0].length)
        const data = frame
          .split(/\r?\n/)
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).replace(/^ /, ''))
          .join('\n')
        if (data) {
          const parsed = eventSchema.safeParse(JSON.parse(data))
          if (parsed.success) onEvent(parsed.data)
        }
        separator = /\r?\n\r?\n/.exec(pending)
      }
      if (pending.length > 65_536)
        throw new Error('Progress frame exceeded its size limit.')
    }
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

export function useResearchEvents(
  owner: string,
  id: string,
  attempt: number,
  active: boolean,
) {
  const cache = useQueryClient()
  const [events, setEvents] = useState<Progress[]>([])
  const [connected, setConnected] = useState(false)
  const shouldReconnect = useEffectEvent(() => active)

  useEffect(() => {
    const controller = new AbortController()
    let cursor = 0
    let timer: ReturnType<typeof setTimeout>
    let delay = 1500
    // A reconnect replays the whole history; coalesce it into one refetch per burst.
    let refreshTimer: ReturnType<typeof setTimeout> | undefined
    let refreshAgents = false
    function refreshSoon(agents: boolean) {
      refreshAgents ||= agents
      if (refreshTimer) return
      refreshTimer = setTimeout(() => {
        refreshTimer = undefined
        void cache.invalidateQueries({
          queryKey: ['private', 'job', owner, id],
        })
        if (refreshAgents)
          void cache.invalidateQueries({
            queryKey: ['private', 'agents', owner, id],
          })
        refreshAgents = false
      }, 250)
    }
    async function connect() {
      const signal = controller.signal
      try {
        const response = await session.authorized(
          `/research/${id}/events`,
          {
            headers: cursor ? { 'Last-Event-ID': String(cursor) } : undefined,
            signal,
          },
          true,
        )
        if (
          !response.body ||
          !response.headers.get('Content-Type')?.startsWith('text/event-stream')
        )
          throw new Error('Progress unavailable')
        if (signal.aborted) return
        setConnected(true)
        await readEvents(response.body, (event) => {
          if (signal.aborted || event.id <= cursor) return
          cursor = event.id
          if (event.attempt !== attempt) return
          delay = 1500
          setEvents((previous) => [...previous, event].slice(-60))
          refreshSoon(
            event.event_type === 'research.stage_stopped' ||
              event.event_type.endsWith('.completed'),
          )
        })
      } catch {
        // The job query continues polling while progress is unavailable.
      } finally {
        if (!signal.aborted) {
          setConnected(false)
          if (shouldReconnect()) {
            timer = setTimeout(() => void connect(), delay)
            delay = Math.min(delay * 2, 15_000)
          }
        }
      }
    }
    void connect()
    return () => {
      controller.abort()
      clearTimeout(timer)
      clearTimeout(refreshTimer)
    }
  }, [attempt, cache, id, owner])

  return { events, connected }
}
