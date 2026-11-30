import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  ArrowLeft,
  FileText,
  LibraryBig,
  ListTree,
  MessageSquare,
  RotateCcw,
  Square,
  Trash2,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import Followup from '../components/Followup'
import {
  QueryState,
  ReportPanel,
  SourceExplorer,
} from '../components/ResearchArtifacts'
import { useResearchEvents } from '../hooks/useResearchEvents'
import { session, useAccount } from '../hooks/useSession'
import {
  ApiError,
  displayName,
  errorText,
  formatDate,
  isActive,
  post,
} from '../services/research'
import type { Execution, Job } from '../services/research'
import { JobBadge } from './Workspace'

const views = [
  { key: 'activity', label: 'Activity', icon: Activity },
  { key: 'sources', label: 'Sources', icon: LibraryBig },
  { key: 'evidence', label: 'Evidence', icon: ListTree },
  { key: 'report', label: 'Report', icon: FileText },
  { key: 'follow-up', label: 'Follow-up', icon: MessageSquare },
]
const stages = [
  { label: 'Planner', nodes: ['create_research_plan'] },
  {
    label: 'Researcher',
    nodes: ['execute_research', 'additional_research', 'extract_evidence'],
  },
  { label: 'Analyst', nodes: ['analyze_evidence'] },
  { label: 'Verifier', nodes: ['verify_claims'] },
  { label: 'Writer', nodes: ['generate_report'] },
  { label: 'Reviewer', nodes: ['review_report'] },
]

function ActivityPanel({ job, owner }: { job: Job; owner: string }) {
  const { events, connected } = useResearchEvents(
    owner,
    job.id,
    job.attempt,
    isActive(job.status),
  )
  const agents = useQuery({
    queryKey: ['private', 'agents', owner, job.id, job.attempt],
    queryFn: ({ signal }) =>
      session.json<Execution[]>(`/research/${job.id}/agents`, { signal }),
    refetchInterval: isActive(job.status) && !connected ? 5000 : false,
  })
  const latest = events.filter((event) => event.summary.stage).at(-1)
  const running = latest?.event_type.endsWith('.started')
    ? latest.summary.stage
    : undefined
  return (
    <section aria-label="Agent activity">
      <div className="activity-heading">
        <h2>Agent activity</h2>
        {isActive(job.status) && (
          <span className="outline-label">
            {connected ? 'Live updates' : 'Checking periodically'}
          </span>
        )}
      </div>
      <ol className="pipeline phase-pipeline">
        {stages.map(({ label, nodes }, index) => {
          const execution = agents.data
            ?.filter((row) => nodes.includes(row.agent_name))
            .at(-1)
          const state =
            isActive(job.status) && running && nodes.includes(running)
              ? 'Running'
              : execution
                ? execution.execution_status === 'ok'
                  ? 'Completed'
                  : displayName(execution.execution_status)
                : isActive(job.status)
                  ? 'Pending'
                  : 'Not run'
          return (
            <li className="pipeline-stage" key={label}>
              <span className="stage-index">0{index + 1}</span>
              <strong>{label}</strong>
              <span
                className={state === 'Running' ? 'live-stage' : 'stage-state'}
              >
                {state}
              </span>
            </li>
          )
        })}
      </ol>
      <QueryState
        pending={agents.isPending}
        failure={agents.error}
        retry={() => void agents.refetch()}
      >
        {agents.data?.length ? (
          <ul className="artifact-list execution-list">
            {[...agents.data].reverse().map((row) => (
              <li key={row.id}>
                <div>
                  <strong>{displayName(row.agent_name)}</strong>
                  <small>
                    {formatDate(row.started_at)} →{' '}
                    {formatDate(row.completed_at)}
                  </small>
                  {row.error_message && (
                    <small className="form-error">
                      {displayName(row.error_message)}
                    </small>
                  )}
                </div>
                <span>{(row.duration_ms / 1000).toFixed(2)} s</span>
                <span className="outline-label">
                  {row.execution_status === 'ok'
                    ? 'Completed'
                    : displayName(row.execution_status)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="panel-message">No completed stages yet.</p>
        )}
      </QueryState>
    </section>
  )
}

function SessionView({ job, owner }: { job: Job; owner: string }) {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const cache = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const current =
    views.find((view) => view.key === params.get('view'))?.key ?? 'activity'
  const action = useMutation({
    mutationFn: async (kind: 'cancel' | 'retry' | 'delete') => {
      if (kind === 'delete') {
        await session.authorized(`/research/${job.id}`, { method: 'DELETE' })
        return
      }
      const updated = await session.json<Job>(
        `/research/${job.id}/${kind}`,
        post(),
      )
      cache.setQueryData(['private', 'job', owner, job.id], updated)
    },
    onSuccess: (_result, kind) => {
      void cache.invalidateQueries({ queryKey: ['private', 'jobs', owner] })
      if (kind === 'delete') navigate('/research', { replace: true })
      else
        void cache.invalidateQueries({
          queryKey: ['private', 'job', owner, job.id],
        })
    },
  })
  const active = isActive(job.status)
  const canRetry =
    job.attempt < 3 &&
    ['failed', 'cancelled', 'incomplete', 'needs_human_review'].includes(
      job.status,
    )
  const age = job.completed_at
    ? Math.max(
        0,
        Math.round(
          (Date.parse(job.completed_at) - Date.parse(job.created_at)) / 1000,
        ),
      )
    : null
  return (
    <>
      <Link className="text-action back-link" to="/research">
        <ArrowLeft size={15} /> Research history
      </Link>
      <header className="page-heading run-heading">
        <div>
          <span className="eyebrow">
            RESEARCH SESSION / ATTEMPT {job.attempt}
          </span>
          <h1>{job.title}</h1>
        </div>
        <JobBadge status={job.status} />
      </header>
      <p className="research-question">{job.research_query}</p>
      <div className="action-row run-actions">
        {active && (
          <button
            className="secondary-button"
            disabled={job.cancel_requested || action.isPending}
            onClick={() => action.mutate('cancel')}
          >
            <Square size={14} />{' '}
            {job.cancel_requested
              ? 'Cancellation requested'
              : 'Cancel research'}
          </button>
        )}
        {canRetry && (
          <button
            className="secondary-button"
            disabled={action.isPending}
            onClick={() => action.mutate('retry')}
          >
            <RotateCcw size={14} /> Retry research
          </button>
        )}
        {!active && !confirm && (
          <button
            className="icon-button destructive"
            disabled={action.isPending}
            onClick={() => setConfirm(true)}
            title="Delete session"
            aria-label="Delete session"
          >
            <Trash2 size={15} />
          </button>
        )}
        {confirm && (
          <>
            <button
              className="secondary-button destructive"
              disabled={action.isPending}
              onClick={() => action.mutate('delete')}
            >
              Delete permanently
            </button>
            <button
              className="secondary-button"
              disabled={action.isPending}
              onClick={() => setConfirm(false)}
            >
              Keep session
            </button>
          </>
        )}
      </div>
      {job.error_code && (
        <p className="form-error" role="status">
          {errorText(new ApiError(0, job.error_code)) ===
          'The request could not be completed. Try again.'
            ? displayName(job.error_code)
            : errorText(new ApiError(0, job.error_code))}
        </p>
      )}
      {action.isError && (
        <p className="form-error" role="alert">
          {errorText(action.error)}
        </p>
      )}
      <dl className="run-stats">
        <div>
          <dt>Sources</dt>
          <dd>{job.source_count}</dd>
        </div>
        <div>
          <dt>Evidence</dt>
          <dd>{job.evidence_count}</dd>
        </div>
        <div>
          <dt>Tokens</dt>
          <dd>{job.token_usage.total_tokens?.toLocaleString() ?? '—'}</dd>
        </div>
        <div>
          <dt>Time since submission</dt>
          <dd>{age == null ? '—' : `${Math.floor(age / 60)}m ${age % 60}s`}</dd>
        </div>
      </dl>
      <p className="run-id">
        Session ID <code>{job.id}</code>
      </p>
      <nav className="view-tabs" aria-label="Research views">
        {views.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            aria-current={current === key ? 'page' : undefined}
            onClick={() => setParams({ view: key })}
          >
            <Icon size={16} /> {label}
          </button>
        ))}
      </nav>
      {current === 'activity' && (
        <ActivityPanel key={job.attempt} job={job} owner={owner} />
      )}
      {current === 'sources' && <SourceExplorer job={job} owner={owner} />}
      {current === 'evidence' && (
        <SourceExplorer job={job} owner={owner} evidenceOnly />
      )}
      {current === 'report' && <ReportPanel job={job} owner={owner} />}
      {current === 'follow-up' && (
        <Followup key={job.attempt} job={job} owner={owner} />
      )}
    </>
  )
}

export default function ResearchDetail() {
  const { id = '' } = useParams()
  const owner = useAccount((state) => state.user?.id ?? '')
  const valid = /^[\da-f-]{36}$/i.test(id)
  const job = useQuery({
    queryKey: ['private', 'job', owner, id],
    enabled: valid && !!owner,
    queryFn: ({ signal }) => session.json<Job>(`/research/${id}`, { signal }),
    refetchInterval: ({ state }) =>
      isActive(state.data?.status) ? 3500 : false,
    retry: (count, error) =>
      !(error instanceof ApiError && [401, 404].includes(error.status)) &&
      count < 1,
  })
  if (!valid)
    return (
      <p className="panel-message" role="alert">
        This research session is not available.
      </p>
    )
  return (
    <QueryState
      pending={job.isPending}
      failure={job.error}
      retry={() => void job.refetch()}
    >
      {job.data && <SessionView key={id} job={job.data} owner={owner} />}
    </QueryState>
  )
}
