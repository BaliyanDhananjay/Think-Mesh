import { useQuery } from '@tanstack/react-query'
import { LogOut, Save } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { session, signOut, useAccount } from '../hooks/useSession'
import { formatDate } from '../services/research'
import { useWorkspace } from '../store/workspace'

type ResearchConfiguration = {
  provider: string | null
  model: string | null
  max_output_tokens: number
  configured: boolean
}

export default function Settings() {
  const user = useAccount((state) => state.user)
  const { defaultDepth, defaultBudget, setResearchDefaults } = useWorkspace()
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState('')
  const config = useQuery({
    queryKey: ['private', 'research-settings', user?.id],
    enabled: !!user,
    queryFn: ({ signal }) =>
      session.json<ResearchConfiguration>('/auth/research-settings', {
        signal,
      }),
  })
  if (!user) return null

  async function logout() {
    setPending(true)
    try {
      await signOut()
    } catch {
      return
    } finally {
      setPending(false)
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const depth = form.get('depth')
    const rawBudget = form.get('budget')
    const budget = rawBudget === '' ? null : Number(rawBudget)
    if (depth !== 'quick' && depth !== 'standard' && depth !== 'deep') return
    if (
      budget !== null &&
      (!Number.isInteger(budget) || budget < 1 || budget > 50)
    )
      return
    setResearchDefaults(depth, budget)
    setNotice('Research defaults saved on this device.')
  }

  return (
    <section className="compact-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">ACCOUNT</span>
          <h1>
            Settings<span className="heading-dot">.</span>
          </h1>
        </div>
      </header>
      <h2 className="section-title">Profile</h2>
      <dl className="detail-fields">
        <dt>Email</dt>
        <dd>{user.email}</dd>
        <dt>Member since</dt>
        <dd>{formatDate(user.created_at)}</dd>
      </dl>
      <h2 className="section-title">Research configuration</h2>
      <dl className="detail-fields">
        <dt>Language model</dt>
        <dd>
          {config.isPending
            ? 'Checking configuration'
            : config.isError
              ? 'Configuration unavailable'
              : config.data.configured
                ? config.data.model
                : 'Not configured'}
        </dd>
        {config.data?.provider && (
          <>
            <dt>Server provider</dt>
            <dd>{config.data.provider}</dd>
          </>
        )}
        {config.data?.configured && (
          <>
            <dt>Output token limit</dt>
            <dd>{config.data.max_output_tokens.toLocaleString()}</dd>
          </>
        )}
        <dt>Token usage</dt>
        <dd>Available on individual runs</dd>
      </dl>
      <h2 className="section-title">Research defaults</h2>
      <form
        className="research-form"
        onSubmit={save}
        onChange={() => setNotice('')}
      >
        <div className="form-columns">
          <label>
            Default depth
            <select name="depth" defaultValue={defaultDepth}>
              <option value="quick">Quick overview</option>
              <option value="standard">Standard</option>
              <option value="deep">Deep research</option>
            </select>
          </label>
          <label>
            Default source budget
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
        </div>
        <div className="action-row">
          <button className="secondary-button">
            <Save size={15} /> Save defaults
          </button>
          {notice && <p role="status">{notice}</p>}
        </div>
      </form>
      <button
        className="secondary-button"
        onClick={() => void logout()}
        disabled={pending}
      >
        <LogOut size={15} /> {pending ? 'Signing out' : 'Sign out'}
      </button>
    </section>
  )
}
