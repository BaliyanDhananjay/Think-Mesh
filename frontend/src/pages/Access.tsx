import { ArrowRight, LogIn, UserPlus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { signIn, useAccount } from '../hooks/useSession'
import { credentials, errorText, request } from '../services/research'

export default function Access({ register = false }: { register?: boolean }) {
  const user = useAccount((state) => state.user)
  const [params] = useSearchParams()
  const returnTo = params.get('next') ?? '/'
  const destination =
    /^\/(?:research(?:\/(?:new|[\da-f-]+))?|settings)?(?:\?[^#]*)?$/i.test(
      returnTo,
    )
      ? returnTo
      : '/'
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  // Remember a successful registration so a failed sign-in can be retried without a 409.
  const [registered, setRegistered] = useState('')
  const next = `?${new URLSearchParams({ next: destination })}`

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const email = String(form.get('email'))
    const password = String(form.get('password'))
    setPending(true)
    setError('')
    try {
      if (register && registered !== email) {
        await request('/auth/register', credentials(email, password))
        setRegistered(email)
      }
      await signIn(email, password)
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  if (user) return <Navigate to={destination} replace />
  const Icon = register ? UserPlus : LogIn
  return (
    <section className="compact-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">THINKMESH ACCOUNT</span>
          <h1>
            {register ? 'Create account' : 'Sign in'}
            <span className="heading-dot">.</span>
          </h1>
        </div>
      </header>
      <form className="research-form" onSubmit={submit}>
        <fieldset disabled={pending} className="form-fields">
          <label>
            Email
            <input
              name="email"
              type="email"
              autoComplete="email"
              required
              maxLength={254}
            />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete={register ? 'new-password' : 'current-password'}
              required
              minLength={register ? 12 : undefined}
              maxLength={128}
            />
          </label>
        </fieldset>
        {register && <small className="muted">At least 12 characters</small>}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="action-row">
          <button className="primary-button" disabled={pending}>
            <Icon size={16} />{' '}
            {pending ? 'Please wait' : register ? 'Create account' : 'Sign in'}
          </button>
          <Link
            className="text-action"
            to={`${register ? '/sign-in' : '/register'}${next}`}
          >
            {register ? 'Sign in instead' : 'Create an account'}{' '}
            <ArrowRight size={14} />
          </Link>
        </div>
      </form>
    </section>
  )
}
