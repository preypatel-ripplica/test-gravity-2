import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../api'
import { LegalFrame } from './LegalPage'

export default function DataDeletionPage() {
  const [searchParams] = useSearchParams()
  const codeFromUrl = searchParams.get('code') || ''
  const [email, setEmail] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [metaStatus, setMetaStatus] = useState(null)

  useEffect(() => {
    if (!codeFromUrl) return undefined
    let cancelled = false
    api
      .metaDataDeletionStatus(codeFromUrl)
      .then((row) => {
        if (!cancelled) setMetaStatus(row)
      })
      .catch(() => {
        if (!cancelled) setMetaStatus({ confirmation_code: codeFromUrl, status: 'unknown' })
      })
    return () => {
      cancelled = true
    }
  }, [codeFromUrl])

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await api.requestDataDeletion(email, note)
      setDone(true)
    } catch (err) {
      setError(err.message || 'Could not send the request')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <LegalFrame title="Data deletion">
      <p>
        You can ask Ripplica to delete the Plug data linked to your email. That includes the account,
        project details, uploaded videos and voice notes, review comments, and stored connection tokens.
      </p>
      <p>
        Signed-in users can also disconnect YouTube, Instagram, and Facebook from Client Profile →
        Connections. Disconnecting stops new access. This request deletes the stored Plug copy. Removing
        the Plug app in Meta settings also clears stored Meta tokens via our deauthorize callback.
      </p>
      {metaStatus ? (
        <div className="card" style={{ padding: 14, marginBottom: 16 }}>
          <strong>Meta deletion request</strong>
          <p style={{ margin: '8px 0 0' }}>
            Confirmation code: <code>{metaStatus.confirmation_code || codeFromUrl}</code>
          </p>
          <p style={{ margin: '6px 0 0' }}>
            Status: {metaStatus.status === 'received' ? 'Received — Meta tokens cleared' : metaStatus.status || 'unknown'}
          </p>
        </div>
      ) : null}
      {done ? (
        <p>Request received. We will email {email} when the deletion is finished.</p>
      ) : (
        <form className="legal-form" onSubmit={handleSubmit}>
          <label htmlFor="deletion-email">Email</label>
          <input
            id="deletion-email"
            type="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
          <label htmlFor="deletion-note">What should we delete?</label>
          <textarea
            id="deletion-note"
            rows={4}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="The whole account, or a connected channel"
          />
          {error ? <div className="error-msg">{error}</div> : null}
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? 'Sending…' : 'Request deletion'}
          </button>
        </form>
      )}
      <p>
        Or email <a href="mailto:privacy@ripplica.com">privacy@ripplica.com</a>.
        {' '}
        <Link to="/privacy">Privacy policy</Link>
      </p>
    </LegalFrame>
  )
}
