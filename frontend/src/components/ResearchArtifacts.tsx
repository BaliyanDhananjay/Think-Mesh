import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Download, FileText, Search } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Link, useSearchParams } from 'react-router-dom'
import { session } from '../hooks/useSession'
import { ApiError, displayName, errorText } from '../services/research'
import type {
  Citation,
  Evidence,
  Job,
  Report,
  Source,
  SourceDetail,
} from '../services/research'

type Props = { job: Job; owner: string }

export function QueryState({
  pending,
  failure,
  retry,
  children,
}: {
  pending: boolean
  failure: unknown
  retry?: () => void
  children: ReactNode
}) {
  if (pending)
    return (
      <p className="panel-message" role="status">
        Loading...
      </p>
    )
  if (failure)
    return (
      <div className="panel-message">
        <p role="alert">{errorText(failure)}</p>
        {retry && (
          <button className="secondary-button" onClick={retry}>
            Retry loading
          </button>
        )}
      </div>
    )
  return children
}

function safeUrl(value: string) {
  try {
    const url = new URL(value)
    return ['http:', 'https:'].includes(url.protocol) &&
      !url.username &&
      !url.password
      ? url.href
      : undefined
  } catch {
    return undefined
  }
}

function Original({ url }: { url: string }) {
  const href = safeUrl(url)
  return href ? (
    <a className="text-action" href={href} target="_blank" rel="noreferrer">
      Original source <ArrowUpRight size={14} />
    </a>
  ) : null
}

function EvidenceList({
  owner,
  id,
  selected,
}: {
  owner: string
  id: string
  selected?: string | null
}) {
  const evidence = useQuery({
    queryKey: ['private', 'evidence', owner, id],
    queryFn: ({ signal }) =>
      session.json<Evidence[]>(`/sources/${id}/evidence`, { signal }),
  })
  return (
    <QueryState
      pending={evidence.isPending}
      failure={evidence.error}
      retry={() => void evidence.refetch()}
    >
      {!evidence.data?.length ? (
        <p className="panel-message">No evidence saved for this source.</p>
      ) : (
        <ul className="artifact-list evidence-list">
          {evidence.data.map((item) => (
            <li
              key={item.id}
              className={item.id === selected ? 'selected-evidence' : undefined}
            >
              <span className="eyebrow">
                {item.evidence_key}
                {item.page_number != null ? ` / PAGE ${item.page_number}` : ''}
                {item.section_heading ? ` / ${item.section_heading}` : ''}
              </span>
              <h3>{item.claim_text}</h3>
              <blockquote>{item.supporting_passage}</blockquote>
              {item.extraction_metadata?.assessments?.length ? (
                <ul className="assessment-list">
                  {item.extraction_metadata.assessments.map((assessment) => (
                    <li key={assessment.claim_id}>
                      <span className="outline-label">
                        {displayName(assessment.status.toLowerCase())}
                      </span>
                      <p>
                        {assessment.claim_id} · This passage{' '}
                        {assessment.relationship}: {assessment.claim_text}
                      </p>
                      <p className="muted">{assessment.explanation}</p>
                      {assessment.citation_mismatch && (
                        <p className="form-error">Citation mismatch</p>
                      )}
                      {assessment.opposing_evidence.map((other, index) => (
                        <Link
                          className="text-action"
                          key={other.evidence_id}
                          to={citationPath(other.source_id, other.evidence_id)}
                        >
                          Opposing evidence {index + 1}{' '}
                          <ArrowUpRight size={14} />
                        </Link>
                      ))}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted assessment-empty">
                  No claim assessment linked to this passage.
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </QueryState>
  )
}

function InspectedSource({
  owner,
  id,
  selected,
  evidenceOnly,
}: {
  owner: string
  id: string
  selected: string | null
  evidenceOnly: boolean
}) {
  const source = useQuery({
    queryKey: ['private', 'source', owner, id],
    queryFn: ({ signal }) =>
      session.json<SourceDetail>(`/sources/${id}`, { signal }),
  })
  return (
    <QueryState
      pending={source.isPending}
      failure={source.error}
      retry={() => void source.refetch()}
    >
      {source.data && (
        <section className="artifact-detail">
          <span className="eyebrow">SOURCE / {source.data.source_key}</span>
          <h2>{source.data.title || 'Untitled source'}</h2>
          <p className="muted">
            {[
              source.data.author,
              source.data.publisher,
              source.data.publication_date,
            ]
              .filter(Boolean)
              .join(' · ') || 'Bibliographic metadata unavailable'}
          </p>
          <Original url={source.data.url} />
          {source.data.provenance.error_code && (
            <p className="muted">
              {displayName(source.data.provenance.error_code)}
            </p>
          )}
          {!evidenceOnly && source.data.extracted_content && (
            <details className="source-text">
              <summary>Retrieved text</summary>
              <p>{source.data.extracted_content}</p>
            </details>
          )}
          <h3 className="section-title">Evidence passages</h3>
          <EvidenceList id={id} owner={owner} selected={selected} />
        </section>
      )}
    </QueryState>
  )
}

export function SourceExplorer({
  job,
  owner,
  evidenceOnly = false,
}: Props & { evidenceOnly?: boolean }) {
  const [params, setParams] = useSearchParams()
  const id = params.get('source')
  const [filter, setFilter] = useState('')
  const sources = useQuery({
    queryKey: ['private', 'sources', owner, job.id, job.attempt, job.status],
    queryFn: ({ signal }) =>
      session.json<Source[]>(`/research/${job.id}/sources`, { signal }),
  })
  const visible =
    sources.data?.filter((item) =>
      [item.title, item.publisher, item.url, item.source_type].some((value) =>
        value?.toLowerCase().includes(filter.toLowerCase()),
      ),
    ) ?? []
  const current =
    id ??
    (evidenceOnly
      ? sources.data?.find((item) => item.retrieval_status === 'retrieved')?.id
      : undefined)
  function choose(source: string) {
    setParams({ view: evidenceOnly ? 'evidence' : 'sources', source })
  }
  return (
    <section
      aria-label={evidenceOnly ? 'Evidence explorer' : 'Sources explorer'}
    >
      <QueryState
        pending={sources.isPending}
        failure={sources.error}
        retry={() => void sources.refetch()}
      >
        {!!sources.data?.length && (
          <label className="search-field">
            <Search size={16} />
            <input
              type="search"
              placeholder="Filter sources"
              aria-label="Filter sources"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
            />
          </label>
        )}
        {!visible.length && (
          <p className="panel-message">
            {sources.data?.length
              ? 'No matching sources.'
              : 'No sources saved for this attempt.'}
          </p>
        )}
        <ul className="artifact-list">
          {visible.map((source) => (
            <li key={source.id}>
              <button
                className="source-select"
                aria-pressed={current === source.id}
                onClick={() => choose(source.id)}
              >
                <div>
                  <strong>{source.title || 'Untitled source'}</strong>
                  <small>
                    {[
                      source.publisher,
                      source.publication_date,
                      displayName(source.source_type),
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </small>
                </div>
                <span className="outline-label">
                  {displayName(source.retrieval_status)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </QueryState>
      {current && /^[\da-f-]{36}$/i.test(current) && (
        <InspectedSource
          owner={owner}
          id={current}
          selected={params.get('evidence')}
          evidenceOnly={evidenceOnly}
        />
      )}
    </section>
  )
}

function reportAnchor(value: string) {
  return value
    .toLowerCase()
    .replace(/[^a-z\d]+/g, '-')
    .replace(/^-|-$/g, '')
}

export function citationPath(source: string, evidence?: string | null) {
  return `?${new URLSearchParams({ view: 'evidence', source, ...(evidence ? { evidence } : {}) })}`
}

function linkedText(
  children: ReactNode,
  citations: Map<string, Citation>,
): ReactNode {
  if (Array.isArray(children))
    return children.map((child) => linkedText(child, citations))
  if (typeof children !== 'string') return children
  return children
    .split(/(\[S\d+(?:\s*[,;]\s*S\d+)*\])/g)
    .map((piece, index) => {
      if (index % 2 === 0) return piece
      const keys = piece.match(/S\d+/g) ?? []
      return (
        <span className="inline-citations" key={index}>
          [
          {keys.map((key, keyIndex) => {
            const citation = citations.get(key)
            return (
              <span key={keyIndex}>
                {keyIndex > 0 && ', '}
                {citation ? (
                  <Link
                    to={citationPath(citation.source_id, citation.evidence_id)}
                    aria-label={`Inspect citation ${key}`}
                  >
                    {key}
                  </Link>
                ) : (
                  key
                )}
              </span>
            )
          })}
          ]
        </span>
      )
    })
}

export function ReportPanel({ job, owner }: Props) {
  const [error, setError] = useState('')
  const [downloading, setDownloading] = useState(false)
  const report = useQuery({
    queryKey: ['private', 'report', owner, job.id, job.attempt, job.status],
    queryFn: async ({ signal }) => {
      try {
        return await session.json<Report>(`/research/${job.id}/report`, {
          signal,
        })
      } catch (failure) {
        if (failure instanceof ApiError && failure.status === 404) return null
        throw failure
      }
    },
  })
  const data = report.data
  const headings =
    data?.content_markdown
      .match(/^## [^\n]+/gm)
      ?.map((heading) => heading.slice(3).trim()) ?? []
  const citations = new Map(
    data?.citations.map((item) => [item.citation_key, item]),
  )

  async function download(format: 'markdown' | 'pdf') {
    if (!data) return
    setError('')
    setDownloading(true)
    try {
      const response = await session.authorized(
        `/reports/${data.id}/export/${format}`,
      )
      const objectUrl = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = `thinkmesh-${job.id}.${format === 'pdf' ? 'pdf' : 'md'}`
      link.click()
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setDownloading(false)
    }
  }

  return (
    <QueryState
      pending={report.isPending}
      failure={report.error}
      retry={() => void report.refetch()}
    >
      {data ? (
        <>
          <div className="action-row report-actions">
            <span className="outline-label">{displayName(data.status)}</span>
            {data.quality_score != null && (
              <span className="muted">
                Review score {data.quality_score.toFixed(2)} / 1
              </span>
            )}
            <button
              className="secondary-button"
              disabled={downloading}
              onClick={() => void download('markdown')}
            >
              <Download size={15} /> Markdown
            </button>
            <button
              className="secondary-button"
              disabled={downloading}
              onClick={() => void download('pdf')}
            >
              <Download size={15} /> PDF
            </button>
          </div>
          {error && (
            <p role="alert" className="form-error">
              {error}
            </p>
          )}
          <div className="report-layout">
            <nav className="report-contents" aria-label="Table of contents">
              <span className="eyebrow">ON THIS PAGE</span>
              {headings.map((heading, index) => (
                <a
                  key={`${index}-${heading}`}
                  href={`#${reportAnchor(heading)}`}
                >
                  {heading}
                </a>
              ))}
            </nav>
            <article className="report-prose">
              <Markdown
                remarkPlugins={[remarkGfm]}
                skipHtml
                components={{
                  img: () => null,
                  h2: ({ children }) => (
                    <h2 id={reportAnchor(String(children))}>{children}</h2>
                  ),
                  p: ({ children }) => <p>{linkedText(children, citations)}</p>,
                  li: ({ children }) => (
                    <li>{linkedText(children, citations)}</li>
                  ),
                  td: ({ children }) => (
                    <td>{linkedText(children, citations)}</td>
                  ),
                  strong: ({ children }) => (
                    <strong>{linkedText(children, citations)}</strong>
                  ),
                  a: ({ href, children }) =>
                    href && safeUrl(href) ? (
                      <a href={safeUrl(href)} target="_blank" rel="noreferrer">
                        {children}
                      </a>
                    ) : (
                      <span>{children}</span>
                    ),
                }}
              >
                {data.content_markdown}
              </Markdown>
              {!!citations.size && (
                <section className="report-citations">
                  <h2>Evidence links</h2>
                  <ul>
                    {[...citations.values()].map((item) => (
                      <li key={item.citation_key}>
                        <Link
                          className="text-action"
                          to={citationPath(item.source_id, item.evidence_id)}
                        >
                          {item.citation_key} · Inspect evidence{' '}
                          <ArrowUpRight size={14} />
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </article>
          </div>
        </>
      ) : (
        <div className="empty-library">
          <FileText size={30} />
          <h3>No report available</h3>
          <p>Once a run saves a report, it appears here.</p>
        </div>
      )}
    </QueryState>
  )
}
