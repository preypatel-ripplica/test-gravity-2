import { useEffect, useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import PlugMark from '../plug/components/PlugMark'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { homeFor } from '../utils/clientHome'

export default function SignupPage() {
  const { token, user, loading, startSession } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [pending, setPending] = useState(null)

  useEffect(() => {
    const code = params.get('google_code')
    if (!code) {
      if (params.get('google_auth') === 'unverified') {
        setError('That Google account has not confirmed its email.')
      } else if (params.get('google_auth') === 'error') {
        setError('Google sign-in did not finish. Try again.')
      }
      return undefined
    }
    let cancelled = false
    setSubmitting(true)
    api.finishGoogleSignup(code)
      .then((data) => startSession(data.token, data.user))
      .then((me) => {
        if (!cancelled) navigate(homeFor(me), { replace: true })
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || 'Google sign-in failed')
      })
      .finally(() => {
        if (!cancelled) setSubmitting(false)
      })
    return () => {
      cancelled = true
    }
  }, [params, startSession, navigate])

  if (!loading && token && user && !params.get('google_code')) {
    return <Navigate to={homeFor(user)} replace />
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      const result = await api.signup({ name, email, password })
      setPending(result)
    } catch (err) {
      setError(err.message || 'Could not create the account')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-body">
        <div className="logo">
          <PlugMark size={56} />
        </div>
        <h1 className="login-wordmark">Plug</h1>
        <p className="login-tagline">Create your account</p>
        <span className="brand-bar" />
        <p className="subtitle">Verify your email, or continue with Google. Then set up the practice.</p>

        <div className="card login-box">
          {pending ? (
            <div className="signup-pending">
              <p>
                {pending.mailed
                  ? `We sent a verification link to ${pending.email}.`
                  : `Open the verification link for ${pending.email}.`}
              </p>
              {pending.verification_url ? (
                <a className="btn btn-primary btn-block" href={pending.verification_url}>
                  Verify email
                </a>
              ) : null}
            </div>
          ) : (
            <form onSubmit={handleSubmit}>
              <div className="input-group">
                <label htmlFor="signup-name">Name</label>
                <input id="signup-name" required value={name} onChange={(event) => setName(event.target.value)} />
              </div>
              <div className="input-group">
                <label htmlFor="signup-email">Email</label>
                <input
                  id="signup-email"
                  type="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              </div>
              <div className="input-group">
                <label htmlFor="signup-password">Password</label>
                <input
                  id="signup-password"
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </div>
              {error ? <div className="error-msg">{error}</div> : null}
              <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
                {submitting ? 'Creating…' : 'Create account'}
              </button>
              <a className="btn btn-secondary btn-block" href="/auth.google.start">
                Continue with Google
              </a>
            </form>
          )}
        </div>
        <p className="login-footer">
          <Link to="/login">Sign in</Link>
          {' · '}
          <Link to="/privacy">Privacy</Link>
          {' · '}
          <Link to="/terms">Terms</Link>
          {' · '}
          <Link to="/data-deletion">Data deletion</Link>
        </p>
      </div>
    </div>
  )
}
