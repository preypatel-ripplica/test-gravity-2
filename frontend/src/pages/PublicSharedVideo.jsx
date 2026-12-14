import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import ReviewVideoPlayer from '../components/ReviewVideoPlayer'
import PlugMark from '../plug/components/PlugMark'

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

export default function PublicSharedVideo() {
  const { token } = useParams()
  const videoRef = useRef(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [payload, setPayload] = useState(null)
  const [comment, setComment] = useState('')
  const [playhead, setPlayhead] = useState(0)
  const [submitting, setSubmitting] = useState(false)

  async function load({ quiet = false } = {}) {
    if (!token) return
    if (!quiet) {
      setLoading(true)
      setError('')
    }
    try {
      const data = await api.getPublicSharedVideo(token)
      setPayload(data)
      setError('')
    } catch (err) {
      if (!quiet) {
        const raw = String(err.message || '')
        const missing = /404|invalid or expired/i.test(raw)
        setError(
          missing
            ? 'This review link is no longer active. Ask for a fresh link from the team.'
            : raw || 'Could not open this link',
        )
        setPayload(null)
      }
    } finally {
      if (!quiet) setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [token])

  const videoSrc = String(payload?.video_url || '').trim()
  const downloadHref = token ? api.publicSharedVideoDownloadUrl(token) : ''
  const transferFailed = payload?.status === 'failed' || payload?.status === 'cancelled'
  const preparing = Boolean(payload) && !videoSrc && (payload.status === 'transferring' || payload.status === 'pending')
  const transferPercent = Math.max(0, Math.min(100, Number(payload?.transfer_percent || 0)))

  useEffect(() => {
    if (!preparing) return undefined
    const tick = window.setInterval(() => {
      load({ quiet: true })
    }, 2000)
    return () => window.clearInterval(tick)
  }, [preparing, token])

  async function submitComment(event) {
    event.preventDefault()
    const text = comment.trim()
    if (!text || !token) return
    setSubmitting(true)
    try {
      const data = await api.addPublicSharedVideoComment(token, {
        text,
        timestampSeconds: playhead,
      })
      setPayload(data)
      setComment('')
    } catch (err) {
      setError(err.message || 'Could not save the comment')
    } finally {
      setSubmitting(false)
    }
  }

  const comments = Array.isArray(payload?.comments) ? payload.comments : []

  return (
    <div className="public-share-page">
      <header className="public-share-brand">
        <Link to="/login" className="public-share-logo">
          <PlugMark size={36} />
          <span>Plug</span>
        </Link>
        <p>Video review</p>
      </header>

      <main className="public-share-main">
        {loading ? <p className="tracker-hint">Loading…</p> : null}
        {!loading && error ? <p className="public-share-error">{error}</p> : null}
        {!loading && payload ? (
          <>
            <h1>{payload.title || 'Video review'}</h1>
            {videoSrc ? (
              <div className="public-share-stage">
                <ReviewVideoPlayer
                  ref={videoRef}
                  src={videoSrc}
                  onTimeUpdate={(event) => setPlayhead(event.currentTarget.currentTime || 0)}
                />
              </div>
            ) : (
              <div className="public-share-preparing">
                <div className="public-share-preparing-card">
                  <div className="public-share-preparing-spinner" aria-hidden="true" />
                  <h2>
                    {transferFailed ? 'Video not ready' : 'Video is being prepared'}
                  </h2>
                  <p>
                    {transferFailed
                      ? 'This video failed to copy into Plug. Ask the team to paste the Drive link again.'
                      : 'You can keep this tab open — it will start playing automatically when the copy finishes.'}
                  </p>
                  {preparing ? (
                    <div className="tracker-transfer-progress">
                      <div className="tracker-transfer-progress-meta">
                        <span>Copying into Plug</span>
                        <strong>{transferPercent}%</strong>
                      </div>
                      <div
                        className={`tracker-transfer-progress-track${transferPercent > 0 ? '' : ' is-indeterminate'}`}
                        role="progressbar"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={transferPercent}
                      >
                        <span style={transferPercent > 0 ? { width: `${transferPercent}%` } : undefined} />
                      </div>
                    </div>
                  ) : null}
                </div>
              </div>
            )}

            <section className="public-share-comments">
              <div className="public-share-comments-head">
                <h2>Comments</h2>
                {videoSrc && downloadHref ? (
                  <a className="public-share-download" href={downloadHref} download>
                    <i className="fa-solid fa-arrow-down" aria-hidden="true" />
                    Download
                  </a>
                ) : null}
              </div>
              <ul className="client-review-list">
                {comments.length === 0 ? <li className="tracker-hint">No comments yet.</li> : null}
                {comments.map((row) => (
                  <li key={row.id}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => {
                        if (!videoRef.current) return
                        videoRef.current.currentTime = Number(row.timestamp_seconds) || 0
                        videoRef.current.play?.()
                      }}
                    >
                      {formatClock(row.timestamp_seconds)}
                    </button>
                    <span>{row.text}</span>
                  </li>
                ))}
              </ul>
              {videoSrc ? (
                <form className="public-share-form" onSubmit={submitComment}>
                  <input
                    className="form-control"
                    value={comment}
                    placeholder={`Comment at ${formatClock(playhead)}`}
                    onChange={(event) => setComment(event.target.value)}
                  />
                  <button type="submit" className="btn btn-primary" disabled={submitting || !comment.trim()}>
                    {submitting ? 'Saving…' : `Add comment at ${formatClock(playhead)}`}
                  </button>
                </form>
              ) : null}
            </section>
          </>
        ) : null}
      </main>
    </div>
  )
}
