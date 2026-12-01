import { z } from 'zod'

const dependencyStatus = z.enum(['ok', 'unavailable', 'not_configured'])
export const healthSchema = z.object({
  status: z.enum(['ok', 'degraded']),
  service: z.string(),
  version: z.string(),
  checks: z.record(z.string(), dependencyStatus),
})
export type HealthResponse = z.infer<typeof healthSchema>

export const apiBase = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(
  /\/$/,
  '',
)

export const environmentLabel = import.meta.env.DEV
  ? 'Development'
  : 'Production'

export async function fetchHealth(
  ready: boolean,
  signal?: AbortSignal,
): Promise<HealthResponse> {
  const timeout = AbortSignal.timeout(6000)
  const response = await fetch(`${apiBase}/health${ready ? '/ready' : ''}`, {
    headers: { Accept: 'application/json' },
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  })
  if (!response.ok && !(ready && response.status === 503)) {
    throw new Error('The API could not be reached.')
  }
  return healthSchema.parse(await response.json())
}
