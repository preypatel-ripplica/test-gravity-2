import { useEffect, useRef, useState } from 'react'
import api from '../../api'
import TrackerAudioPlayer from './TrackerAudioPlayer'
import TrackerPublishVideo from './TrackerPublishVideo'
import TrackerYtMetadata from './TrackerYtMetadata'
import { isVideoCard, stageList } from './trackerUtils'

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

function stageIndex(card, stageId) {
  const stages = stageList(card.type)
  return stages.findIndex((row) => row.id === stageId)
}

function canRecordVoice(card) {
  if (!isVideoCard(card.type)) return false
  if (String(card.assets?.video_url || '').trim()) return false
  if (!String(card.assets?.script_text || '').trim()) return false
  const stage = card.stage || 'planned'
  return stage === 'script_generated' || stage === 'audio_generated'
}

function canReview(card) {
  if (!isVideoCard(card.type)) return false
  if (!playableVideoUrl(card.assets?.video_url)) return false
  if (card.review_state === 'changes' || card.review_state === 'approved') return false
  const current = stageIndex(card, card.stage || 'planned')
  const shared = stageIndex(card, 'shared_with_doctor')
  return shared >= 0 && current >= shared
}

function canPublish(card) {
  return isVideoCard(card.type) && card.review_state === 'approved' && Boolean(playableVideoUrl(card.assets?.video_url))
}

function playableVideoUrl(value) {
  const url = String(value || '').trim()
  if (!/^https?:/i.test(url)) return ''
  if (/drive\.google\.com|docs\.google\.com/i.test(url)) return ''
  return url
}

function actionFor(card) {
  if (canRecordVoice(card)) return 'voice'
  if (canReview(card)) return 'review'
  if (canPublish(card)) return 'publish'
  return ''
}

export default function ClientTrackerCard({ card, weekContext }) {
  const stages = stageList(card.type)
  const current = Math.max(0, stages.findIndex((row) => row.id === (card.stage || 'planned')))
  const stage = stages[current]
  const action = actionFor(card)
  const savedAudio = String(card.assets?.audio_url || '').trim()
  const { token, clientId, year, month, week, toast, onWeekUpdate } = weekContext || {}
  const [open, setOpen] = useState(Boolean(action))
  const [playhead, setPlayhead] = useState(0)
  const frameRef = useRef(null)
  const [recording, setRecording] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [levels, setLevels] = useState(() => Array(16).fill(0.15))
  const [voiceFile, setVoiceFile] = useState(null)
  const [voiceUrl, setVoiceUrl] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [comment, setComment] = useState('')
  const recorderRef = useRef(null)
  const chunksRef = useRef([])
  const videoRef = useRef(null)
  const meterRef = useRef(null)

  useEffect(() => {
    if (!recording) return undefined
    const started = Date.now()
    const tick = window.setInterval(() => {
      setElapsed(Math.floor((Date.now() - started) / 1000))
    }, 200)
    return () => window.clearInterval(tick)
  }, [recording])

  useEffect(() => () => {
    meterRef.current?.stop()
    const recorder = recorderRef.current
    recorder?.stream?.getTracks?.().forEach((track) => track.stop())
    if (voiceUrl) URL.revokeObjectURL(voiceUrl)
  }, [voiceUrl])

  function stopMeter() {
    meterRef.current?.stop()
    meterRef.current = null
    setLevels(Array(16).fill(0.15))
  }

  function startMeter(stream) {
    const context = new AudioContext()
    const source = context.createMediaStreamSource(stream)
    const analyser = context.createAnalyser()
    analyser.fftSize = 64
    source.connect(analyser)
    const data = new Uint8Array(analyser.frequencyBinCount)
    let frame = 0
    const draw = () => {
      analyser.getByteFrequencyData(data)
      const next = Array.from({ length: 16 }, (_, index) => {
        const value = data[index] || 0
        return Math.max(0.12, Math.min(1, value / 140))
      })
      setLevels(next)
      frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    meterRef.current = {
      stop() {
        cancelAnimationFrame(frame)
        source.disconnect()
        context.close().catch(() => {})
      },
    }
  }

  async function startRecording() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mime = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : ''
      const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
      chunksRef.current = []
      recorder.ondataavailable = (event) => {
        if (event.data?.size) chunksRef.current.push(event.data)
      }
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop())
        stopMeter()
        const type = recorder.mimeType || 'audio/webm'
        const blob = new Blob(chunksRef.current, { type })
        setVoiceUrl((currentUrl) => {
          if (currentUrl) URL.revokeObjectURL(currentUrl)
          return URL.createObjectURL(blob)
        })
        const extension = type.includes('mp4') ? 'm4a' : 'webm'
        setVoiceFile(new File([blob], `voice.${extension}`, { type: type.split(';')[0] || 'audio/webm' }))
      }
      recorderRef.current = recorder
      setElapsed(0)
      setVoiceFile(null)
      startMeter(stream)
      recorder.start()
      setRecording(true)
    } catch (err) {
      toast(err?.message || 'Allow the microphone to record', 'error')
    }
  }

  function stopRecording() {
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop()
    }
    setRecording(false)
  }

  async function submitVoice() {
    if (!voiceFile || !token || !clientId || submitting) return
    setSubmitting(true)
    try {
      const result = await api.submitClientVoice(
        token,
        { clientId, year, month, week, cardId: card.id },
        voiceFile,
      )
      onWeekUpdate?.(result)
      setVoiceFile(null)
      setVoiceUrl((currentUrl) => {
        if (currentUrl) URL.revokeObjectURL(currentUrl)
        return ''
      })
      toast('Voice submitted', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSubmitting(false)
    }
  }

  async function submitComment(event) {
    event.preventDefault()
    const text = comment.trim()
    if (!text || !token || !clientId) return
    const timestamp = videoRef.current?.currentTime || 0
    setSubmitting(true)
    try {
      const result = await api.addClientReview(token, {
        clientId,
        year,
        month,
        week,
        cardId: card.id,
        text,
        timestampSeconds: timestamp,
      })
      onWeekUpdate?.(result)
      setComment('')
      toast('Comment added', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSubmitting(false)
    }
  }

  async function decide(actionName) {
    if (!token || !clientId || submitting) return
    setSubmitting(true)
    try {
      const result = await api.clientVideoDecision(token, {
        clientId, year, month, week, cardId: card.id, action: actionName,
      })
      onWeekUpdate?.(result)
      toast(actionName === 'approve' ? 'Video approved' : 'Sent back for changes', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSubmitting(false)
    }
  }

  async function saveTopic(next) {
    const topicId = String(next?.topic_id || '').trim()
    if (!topicId || topicId === String(card.topic_id || '') || !token || !clientId) return
    const result = await api.clientVideoDecision(token, {
      clientId, year, month, week, cardId: card.id, action: 'topic', topicId,
    })
    onWeekUpdate?.(result)
  }

  const videoSrc = playableVideoUrl(card.assets?.video_url)
  const comments = Array.isArray(card.review_comments) ? card.review_comments : []
  const tone = action === 'voice' ? 'is-voice' : action === 'review' ? 'is-review' : ''
  const askedAgain = Boolean(card.voice_request) && !savedAudio && !voiceFile
  const statusLabel = recording
    ? 'Recording'
    : voiceFile
      ? 'Take ready'
      : savedAudio
        ? 'Voice submitted'
        : askedAgain
          ? 'Record again'
          : 'Ready to record'

  return (
    <article className={`tracker-expanded-card client-tracker-card ${tone}${open ? ' is-open' : ''}${recording ? ' is-recording' : ''}`}>
      <button type="button" className="client-card-summary" onClick={() => { if (!recording) setOpen((value) => !value) }}>
        <strong className="tracker-collapsed-title">{card.title || 'Untitled'}</strong>
        <span className="tracker-current-stage">{stage?.label || 'Planned'}</span>
        {action === 'voice' ? <span className="tracker-pill tracker-pill-blue">Record voice</span> : null}
        {action === 'review' ? <span className="tracker-pill tracker-pill-green">Review video</span> : null}
        {action === 'publish' ? <span className="tracker-pill tracker-pill-green">Ready to post</span> : null}
        <i className={`fa-solid fa-chevron-${open ? 'up' : 'down'}`} aria-hidden="true" />
      </button>

      {open && action === 'voice' ? (
        <div className="client-panel">
          <div className={`voice-live${recording ? ' is-on' : ''}`} role="status">
            <span className="voice-live-dot" />
            <span className="tracker-kicker">{statusLabel}</span>
            <span className="voice-live-time">{formatClock(recording ? elapsed : 0)}</span>
          </div>

          <div className="voice-script" aria-label="Script">
            <pre>{card.assets?.script_text}</pre>
          </div>

          <div className="voice-meter" aria-hidden="true">
            {levels.map((level, index) => (
              <span key={index} style={{ transform: `scaleY(${recording ? level : 0.15})` }} />
            ))}
          </div>

          <div className="client-action-row">
            {recording ? (
              <button type="button" className="btn btn-danger" onClick={stopRecording}>
                <i className="fa-solid fa-stop" /> Stop
              </button>
            ) : (
              <button type="button" className="btn btn-secondary" onClick={startRecording}>
                <i className="fa-solid fa-microphone" />
                {voiceFile || savedAudio ? 'Record again' : 'Record'}
              </button>
            )}
            {voiceUrl || savedAudio ? <TrackerAudioPlayer src={voiceUrl || savedAudio} /> : null}
            {voiceFile ? (
              <button type="button" className="btn btn-primary" disabled={submitting || recording} onClick={submitVoice}>
                {submitting ? 'Submitting…' : 'Submit voice'}
              </button>
            ) : null}
          </div>
          {savedAudio && !voiceFile && !recording ? (
            <p className="tracker-hint">This voice is saved. Record again only if you want to replace it.</p>
          ) : null}
          {askedAgain && !recording ? (
            <p className="tracker-hint">{String(card.voice_request?.message || '').trim() || 'The team asked for a new recording.'}</p>
          ) : null}
        </div>
      ) : null}

      {open && (action === 'review' || action === 'publish') && videoSrc ? (
        <div className="tracker-video-stage" ref={frameRef}>
          <video
            ref={videoRef}
            src={videoSrc}
            controls
            playsInline
            preload="metadata"
            onTimeUpdate={(event) => setPlayhead(event.currentTarget.currentTime || 0)}
          />
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => frameRef.current?.requestFullscreen?.()}>
            Full screen
          </button>
        </div>
      ) : null}

      {open && action === 'review' ? (
        <div className="client-panel">
          {videoSrc ? null : <p className="tracker-hint">The video link cannot play in the app yet.</p>}
          <ul className="client-review-list">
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
          <form className="client-action-row" onSubmit={submitComment}>
            <input
              className="form-control"
              value={comment}
              placeholder={`Comment at ${formatClock(playhead)}`}
              onChange={(event) => setComment(event.target.value)}
            />
            <button type="submit" className="btn btn-primary btn-sm" disabled={submitting || !comment.trim()}>
              {`Add comment at ${formatClock(playhead)}`}
            </button>
          </form>
          <div className="tracker-asset-actions">
            <button type="button" className="btn btn-secondary" disabled={submitting} onClick={() => decide('changes')}>
              Ask for changes
            </button>
            <button type="button" className="btn btn-primary" disabled={submitting} onClick={() => decide('approve')}>
              Approve
            </button>
          </div>
        </div>
      ) : null}

      {open && action === 'publish' ? (
        <div className="client-panel">
          <p className="tracker-hint">Generate the title and description, then post the video.</p>
          <TrackerYtMetadata card={card} weekContext={weekContext} onChange={saveTopic} />
          <TrackerPublishVideo card={card} weekContext={weekContext} onChange={saveTopic} />
        </div>
      ) : null}

      {open && !action ? (
        <ol className="client-stage-list">
          {stages.map((row, index) => (
            <li key={row.id} className={index < current ? 'is-done' : index === current ? 'is-current' : ''}>
              {row.label}
            </li>
          ))}
        </ol>
      ) : null}
    </article>
  )
}
