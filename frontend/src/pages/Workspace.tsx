import { useQuery } from '@tanstack/react-query'
import {
  ArrowRight,
  BookOpen,
  FileSearch,
  GitBranch,
  Layers3,
  Plus,
  ScanLine,
  ShieldCheck,
} from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ConnectionPanel } from '../components/ConnectionPanel'
import { useAccount, session } from '../hooks/useSession'
import {
  displayName,
  errorText,
  formatDate,
  isActive,
} from '../services/research'
import type { Job } from '../services/research'

const example = 'Compare the stability and performance of sorting algorithms.'
const pageSize = 25
const workflow = [
  { name: 'Plan', icon: GitBranch },
  { name: 'Research', icon: ScanLine },
  { name: 'Analyze', icon: Layers3 },
  { name: 'Verify', icon: ShieldCheck },
  { name: 'Write', icon: FileSearch },
  { name: 'Review', icon: BookOpen },
]

export function JobBadge({ status }: { status: Job['status'] }) {
  return (
    <span className={`job-badge job-${status}`}>{displayName(status)}</span>
  )
}

export default function Workspace({ history = false }: { history?: boolean }) {
  const user = useAccount((state) => state.user)
  const [page, setPage] = useState(0)
  const jobs = useQuery({
    queryKey: ['private', 'jobs', user?.id, page],
    enabled: !!user,
    queryFn: ({ signal }) =>
      session.json<Job[]>(
        `/research?limit=${pageSize}&offset=${page * pageSize}`,
        { signal },
      ),
    refetchInterval: ({ state }) =>
      state.data?.some((job) => isActive(job.status)) ? 4000 : false,
  })

  return (
    <>
      <header className="page-heading">
        <div>
          <span className="eyebrow">YOUR WORKSPACE</span>
          <h1>
            {history ? 'Research history' : 'Research overview'}
            <span className="heading-dot">.</span>
          </h1>
        </div>
        <Link className="primary-button" to="/research/new">
          <Plus size={17} /> New research
        </Link>
      </header>
      <div className={history ? '' : 'overview-grid'}>
        <section className="library" aria-labelledby="library-title">
          <div className="section-heading">
            <div>
              <span className="eyebrow">LIBRARY</span>
              <h2 id="library-title">Research sessions</h2>
            </div>
            {!history && user && (
              <Link className="text-action" to="/research">
                View history <ArrowRight size={14} />
              </Link>
            )}
          </div>
          {!user ? (
            <div className="empty-library">
              <img src="/thinkmesh.svg" alt="" width={46} height={46} />
              <h3>ThinkMesh research workspace</h3>
              <p>Sign in to access your research sessions.</p>
              <Link className="text-action" to="/sign-in">
                Sign in <ArrowRight size={14} />
              </Link>
            </div>
          ) : jobs.isPending ? (
            <p className="panel-message" role="status">
              Loading research sessions...
            </p>
          ) : jobs.isError ? (
            <div className="panel-message">
              <p role="alert">{errorText(jobs.error)}</p>
              <button
                className="secondary-button"
                onClick={() => void jobs.refetch()}
              >
                Retry loading
              </button>
            </div>
          ) : !jobs.data.length && page === 0 ? (
            <div className="empty-library">
              <FileSearch size={34} strokeWidth={1.3} />
              <h3>No research sessions yet</h3>
              <Link className="text-action" to="/research/new">
                Create a research session <ArrowRight size={14} />
              </Link>
            </div>
          ) : (
            <>
              <ul className="job-list">
                {jobs.data.map((job) => (
                  <li key={job.id}>
                    <Link to={`/research/${job.id}`}>
                      <div>
                        <strong>{job.title}</strong>
                        <small>
                          {formatDate(job.created_at)} · {job.source_count}{' '}
                          sources
                          {['completed', 'needs_human_review'].includes(
                            job.status,
                          )
                            ? ' · Report available'
                            : ''}
                        </small>
                      </div>
                      <JobBadge status={job.status} />
                      <ArrowRight size={15} aria-hidden="true" />
                    </Link>
                  </li>
                ))}
              </ul>
              {!jobs.data.length && (
                <p className="panel-message">No more sessions</p>
              )}
              {(page > 0 || jobs.data.length === pageSize) && (
                <div className="panel-message action-row">
                  <button
                    className="secondary-button"
                    disabled={page === 0}
                    onClick={() => setPage(page - 1)}
                  >
                    Previous
                  </button>
                  <span>Page {page + 1}</span>
                  <button
                    className="secondary-button"
                    disabled={jobs.data.length < pageSize}
                    onClick={() => setPage(page + 1)}
                  >
                    Next
                  </button>
                </div>
              )}
            </>
          )}
        </section>
        {!history && <ConnectionPanel />}
      </div>
      {!history && (
        <section className="example-query">
          <div>
            <span className="eyebrow">EXAMPLE QUESTION</span>
            <p>{example}</p>
          </div>
          <Link
            className="text-action"
            to={`/research/new?${new URLSearchParams({ query: example })}`}
          >
            Use question <ArrowRight size={14} />
          </Link>
        </section>
      )}
      {!history && !user && (
        <section
          className="pipeline-section"
          aria-labelledby="workspace-workflow"
        >
          <div className="section-heading">
            <div>
              <span className="eyebrow">THINKMESH</span>
              <h2 id="workspace-workflow">Research workflow</h2>
            </div>
            <span className="outline-label">
              LangGraph · FastAPI · PostgreSQL
            </span>
          </div>
          <ol className="pipeline phase-pipeline">
            {workflow.map(({ name, icon: Icon }, index) => (
              <li className="pipeline-stage" key={name}>
                <span className="stage-index">0{index + 1}</span>
                <Icon size={20} aria-hidden="true" />
                <strong>{name}</strong>
              </li>
            ))}
          </ol>
        </section>
      )}
    </>
  )
}
