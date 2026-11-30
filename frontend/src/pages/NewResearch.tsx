import { ArrowRight, FlaskConical } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { session } from '../hooks/useSession'
import { useWorkspace } from '../store/workspace'
import { errorText, post } from '../services/research'
import type { Depth, Job, Options } from '../services/research'

const depths: { value: Depth; label: string }[] = [
  { value: 'quick', label: 'Quick overview' },
  { value: 'standard', label: 'Standard' },
  { value: 'deep', label: 'Deep research' },
]

export default function NewResearch() {
  const navigate = useNavigate()
  const cache = useQueryClient()
  const [params] = useSearchParams()
  const defaultDepth = useWorkspace((state) => state.defaultDepth)
  const defaultBudget = useWorkspace((state) => state.defaultBudget)
  const [depth, setDepth] = useState<Depth>(defaultDepth)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [submission, setSubmission] = useState<{ body: string; key: string }>()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const field = (name: string) =>
      String(form.get(name) ?? '').trim() || undefined
    const question = field('query') ?? ''
    const description = field('description')
    const query = description ? `${question}\n\n${description}` : question
    const options: Options = {
      depth,
      domain: field('domain'),
      date_from: field('from'),
      date_to: field('to'),
      source_preferences: form
        .getAll('sources')
        .filter(
          (value): value is 'academic' | 'web' =>
            value === 'academic' || value === 'web',
        ),
      max_sources: field('budget') ? Number(field('budget')) : undefined,
    }
    if (
      question.length < 3 ||
      query.length > 2000 ||
      !options.source_preferences.length ||
      (options.date_from &&
        options.date_to &&
        options.date_from > options.date_to)
    ) {
      setError(
        question.length < 3
          ? 'Enter a research question of at least three characters.'
          : query.length > 2000
            ? 'Keep the question and description to 2,000 characters combined.'
            : !options.source_preferences.length
              ? 'Select at least one source preference.'
              : 'The end date must be on or after the start date.',
      )
      return
    }
    const init = post({
      query,
      title: field('title') ?? question.slice(0, 200),
      options,
    })
    const body = init.body as string
    const key = submission?.body === body ? submission.key : crypto.randomUUID()
    setSubmission({ key, body })
    setPending(true)
    setError('')
    try {
      const job = await session.json<Job>('/research', {
        ...init,
        headers: { 'Idempotency-Key': key },
      })
      void cache.invalidateQueries({ queryKey: ['private', 'jobs'] })
      navigate(`/research/${job.id}`)
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <>
      <header className="page-heading">
        <div>
          <span className="eyebrow">RESEARCH / CREATE</span>
          <h1>
            New research<span className="heading-dot">.</span>
          </h1>
        </div>
        <FlaskConical size={25} className="muted" />
      </header>
      <form className="research-form" onSubmit={submit}>
        <fieldset disabled={pending} className="form-fields">
          <label>
            Research question
            <textarea
              name="query"
              rows={4}
              required
              minLength={3}
              maxLength={1200}
              defaultValue={params.get('query')?.slice(0, 1200) ?? ''}
              placeholder="What would you like to investigate?"
            />
          </label>
          <label>
            Description <span className="muted">(optional)</span>
            <textarea name="description" rows={3} maxLength={1000} />
          </label>
          <div className="form-columns">
            <label>
              Session title
              <input name="title" maxLength={200} />
            </label>
            <label>
              Domain
              <input name="domain" maxLength={100} />
            </label>
          </div>
          <fieldset>
            <legend>Research depth</legend>
            <div className="segments">
              {depths.map(({ value, label }) => (
                <label key={value}>
                  <input
                    type="radio"
                    name="depth"
                    checked={depth === value}
                    onChange={() => setDepth(value)}
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="form-columns">
            <label>
              Publication date from
              <input type="date" name="from" />
            </label>
            <label>
              Publication date to
              <input type="date" name="to" />
            </label>
          </div>
          <fieldset>
            <legend>Source preferences</legend>
            <div className="action-row checkbox-row">
              <label>
                <input
                  name="sources"
                  type="checkbox"
                  defaultChecked
                  value="academic"
                />{' '}
                Academic
              </label>
              <label>
                <input
                  name="sources"
                  type="checkbox"
                  defaultChecked
                  value="web"
                />{' '}
                Web
              </label>
            </div>
          </fieldset>
          <label>
            Maximum sources
            <input
              name="budget"
              type="number"
              min={1}
              max={50}
              step={1}
              placeholder="Use depth default"
              defaultValue={defaultBudget ?? ''}
            />
          </label>
        </fieldset>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="action-row">
          <button className="primary-button" disabled={pending}>
            {pending ? 'Submitting' : 'Start research'} <ArrowRight size={17} />
          </button>
        </div>
      </form>
    </>
  )
}
