import { Database, Radio, Server, RefreshCw, ArrowUpRight } from 'lucide-react'
import { useHealth } from '../hooks/useHealth'
import { Status } from './Status'
import type { DisplayStatus } from './Status'

export function ConnectionPanel({ expanded = false }: { expanded?: boolean }) {
  const { live, ready, checking, refresh } = useHealth()
  const apiStatus: DisplayStatus = live.isPending
    ? 'loading'
    : live.isError
      ? 'offline'
      : 'ok'
  const dependency = (name: string): DisplayStatus =>
    ready.isPending
      ? 'loading'
      : ready.isError
        ? 'offline'
        : (ready.data?.checks[name] ?? 'unavailable')
  const services = [
    {
      name: 'API server',
      technology: 'FastAPI',
      icon: Server,
      status: apiStatus,
    },
    {
      name: 'Database',
      technology: 'PostgreSQL',
      icon: Database,
      status: dependency('postgresql'),
    },
    {
      name: 'Message broker',
      technology: 'Redis',
      icon: Radio,
      status: dependency('redis'),
    },
  ]

  return (
    <section
      className={`connections ${expanded ? 'connections-expanded' : ''}`}
      aria-labelledby="connections-title"
    >
      <div className="section-heading">
        <div>
          <span className="eyebrow">INFRASTRUCTURE</span>
          <h2 id="connections-title">Connection health</h2>
        </div>
        <button
          className="icon-button"
          onClick={() => void refresh()}
          disabled={checking}
          aria-label="Refresh connections"
          title="Refresh connections"
        >
          <RefreshCw size={16} className={checking ? 'spin' : ''} />
        </button>
      </div>
      <div className="service-list">
        {services.map(({ name, technology, icon: Icon, status }) => (
          <div className="service-row" key={name}>
            <div className="service-icon">
              <Icon size={18} strokeWidth={1.6} />
            </div>
            <div className="service-name">
              <strong>{name}</strong>
              <span>{technology}</span>
            </div>
            <Status value={status} />
          </div>
        ))}
      </div>
      <div className="connection-footer">
        <span>
          {live.data ? `API v${live.data.version}` : 'API version unavailable'}
        </span>
        <a
          href="/api/v1/health"
          target="_blank"
          rel="noreferrer"
          aria-label="Open API health response"
        >
          Health endpoint <ArrowUpRight size={13} />
        </a>
      </div>
      {expanded && (
        <div className="readiness-summary" role="status">
          <span className="eyebrow">READINESS</span>
          <h3>
            {ready.isPending
              ? 'Checking services'
              : ready.isError
                ? 'API unreachable'
                : ready.data?.status === 'ok'
                  ? 'All dependencies connected'
                  : 'Dependencies need attention'}
          </h3>
          <code>GET /api/v1/health/ready</code>
        </div>
      )}
    </section>
  )
}
