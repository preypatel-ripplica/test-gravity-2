import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import PlugMark from '../plug/components/PlugMark'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { homeFor } from '../utils/clientHome'

export default function VerifyEmailPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const { startSession } = useAuth()
  const [error, setError] = useState('')

  useEffect(() => {
    const token = params.get('token') || ''
    if (!token) {
      setError('This verification link is missing its token.')
      return undefined
    }
    let cancelled = false
    api.verifyEmail(token)
      .then((data) => startSession(data.token, data.user))
      .then((me) => {
        if (!cancelled) navigate(homeFor(me), { replace: true })
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || 'Could not verify this email')
      })
    return () => {
      cancelled = true
    }
  }, [params, startSession, navigate])

  return (
    <div className="login-page">
      <div className="login-body">
        <div className="logo">
          <PlugMark size={56} />
        </div>
        <h1 className="login-wordmark">Plug</h1>
        <p className="subtitle">{error || 'Verifying your email…'}</p>
        {error ? <Link to="/signup">Back to signup</Link> : null}
      </div>
    </div>
  )
}
