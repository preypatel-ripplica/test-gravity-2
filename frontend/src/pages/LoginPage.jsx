import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import PlugMark from '../plug/components/PlugMark'
import { useAuth } from '../context/AuthContext'
import { homeFor } from '../utils/clientHome'

export default function LoginPage() {
  const { login, token, user, loading } = useAuth()
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (!loading && token && user) {
    return <Navigate to={homeFor(user)} replace />
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      const me = await login(username, password)
      navigate(homeFor(me), { replace: true })
    } catch (err) {
      setError(err.message || 'Invalid email or password')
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
        <p className="login-tagline">Grow content with consistency and discipline</p>
        <span className="brand-bar" />
        <p className="login-meta">Internal workspace</p>
        <p className="subtitle">We help content creators create content with just 2 mins of effort every week.</p>

        <div className="card login-box">
          <form onSubmit={handleSubmit}>
            <div className="input-group">
              <label htmlFor="username">Email</label>
              <input
                id="username"
                type="email"
                placeholder="Email"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
            <div className="input-group">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                type="password"
                placeholder="Password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            {error && <div className="error-msg">{error}</div>}
            <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
              {submitting ? 'Signing in...' : 'Sign in'}
            </button>
          </form>
          <p className="login-switch">
            <Link to="/signup">Create an account</Link>
          </p>
        </div>

        <p className="login-footer">
          PLUG &nbsp;·&nbsp; BY RIPPLICA
          <span className="legal-links">
            <Link to="/privacy">Privacy</Link>
            <Link to="/terms">Terms</Link>
            <Link to="/data-deletion">Data deletion</Link>
          </span>
        </p>
      </div>
    </div>
  )
}
