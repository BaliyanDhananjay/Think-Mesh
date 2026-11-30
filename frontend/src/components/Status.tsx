import { Circle } from 'lucide-react'

export type DisplayStatus =
  'ok' | 'unavailable' | 'not_configured' | 'loading' | 'offline'

const labels: Record<DisplayStatus, string> = {
  ok: 'Connected',
  unavailable: 'Unavailable',
  not_configured: 'Not configured',
  loading: 'Checking',
  offline: 'Offline',
}

export function Status({ value }: { value: DisplayStatus }) {
  return (
    <span className={`status status-${value}`}>
      <Circle size={7} fill="currentColor" strokeWidth={0} aria-hidden="true" />
      {labels[value]}
    </span>
  )
}
