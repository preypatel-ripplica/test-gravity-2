import { useEffect, useRef, useState } from 'react'
import api from '../../api'
import TrackerCardHistory from './TrackerCardHistory'
import TrackerDestinations from './TrackerDestinations'
import TrackerNotes from './TrackerNotes'
import TrackerPublishVideo from './TrackerPublishVideo'
import TrackerScriptSlot from './TrackerScriptSlot'
import TrackerStaticGenerate from './TrackerStaticGenerate'
import TrackerAudioPlayer from './TrackerAudioPlayer'
import TrackerYtMetadata from './TrackerYtMetadata'
import { presentationFromClient } from '../../hooks/useClientPresentation'
import {
  COMPLETE_STAGE,
  completeStageId,
  isLinkSharedStage,
  cardStatus,
  confirmChecklist,
  hasDelayProof,
  isDidNotTrack,
  MARKING_DID_NOT_TRACK,
  MARKING_NONE,
  TYPE_LABELS,
  TYPE_PILL,
  calendarWeekDates,
  isoDate,
  isVideoCard,
  livePostsAfterDestChange,
  maybeAdvanceStage,
  nextStageId,
  nextStageLabel,
  nextStageSection,
  sectionForStage,
  stageCheckpointDone,
  stageList,
  templateKind,
  templateMessage,
} from './trackerUtils'

function audienceNoun(weekContext) {
  return presentationFromClient(weekContext?.client).audienceNoun
}

function StatusBadge({ card, weekContext }) {
  const status = cardStatus(card, weekContext)
  return <span className={`tracker-pill tracker-pill-status-${status.id}`}>{status.label}</span>
}

function DidNotTrackButton({ card, onChange }) {
  const marked = isDidNotTrack(card.marking)
  return (
    <button
      type="button"
      className={`btn btn-sm ${marked ? 'btn-danger-confirm' : 'btn-secondary'}`}
      onClick={(event) => {
        event.stopPropagation()
        onChange({
          ...card,
          marking: marked ? MARKING_NONE : MARKING_DID_NOT_TRACK,
        })
      }}
    >
      {marked ? 'Clear did not track' : 'Did not track'}
    </button>
  )
}

function PaidAdsSteps({ card, onChange }) {
  const stages = stageList('paid_ads')
  const current = Math.max(0, stages.findIndex((stage) => stage.id === card.stage))
  function toggle(stageId) {
    const idx = stages.findIndex((stage) => stage.id === stageId)
    if (idx < 0) return
    const nextId = current === idx ? stages[Math.max(0, idx - 1)].id : stageId
    onChange({ ...card, started: true, stage: nextId })
  }
  return (
    <div className="tracker-paid-steps" data-tracker-section="paid_ads">
      {stages.filter((stage) => stage.id !== 'planned').map((stage) => {
        const idx = stages.findIndex((row) => row.id === stage.id)
        const done = idx <= current
        return (
          <label key={stage.id} className={`tracker-paid-step${done ? ' is-on' : ''}`}>
            <input type="checkbox" checked={done} onChange={() => toggle(stage.id)} />
            <span>{stage.label}</span>
          </label>
        )
      })}
    </div>
  )
}

const VIDEO_ACCEPT = 'video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm'

function playableVideoUrl(value) {
  const url = String(value || '').trim()
  if (!/^https?:/i.test(url)) return ''
  if (/drive\.google\.com|docs\.google\.com/i.test(url)) return ''
  return url
}

function saveBlob(blob, filename) {
  const objectUrl = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = filename || 'voice.webm'
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(objectUrl)
}

function VoiceAssetRow({ card, weekContext }) {
  const audio = String(card.assets?.audio_url || '').trim()
  const video = String(card.assets?.video_url || '').trim()
  const requestNote = String(card.voice_request?.message || '').trim()
  const [busy, setBusy] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [asking, setAsking] = useState(false)
  const [note, setNote] = useState('')
  const { token, clientId, year, month, week, toast, onWeekUpdate } = weekContext || {}

  async function downloadVoice() {
    if (!token || !clientId || downloading) return
    setDownloading(true)
    try {
      const file = await api.downloadVoiceRecording(token, {
        clientId, year, month, week, cardId: card.id,
      })
      saveBlob(file.blob, file.filename)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setDownloading(false)
    }
  }

  async function requestAgain(event) {
    event.preventDefault()
    const message = note.trim()
    if (!token || !clientId || busy || !message) return
    setBusy(true)
    try {
      const result = await api.requestVoiceAgain(token, {
        clientId, year, month, week, cardId: card.id, message,
      })
      onWeekUpdate?.(result)
      setAsking(false)
      setNote('')
      toast('Asked for a new recording', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="tracker-voice-block" data-tracker-section="audio">
      <div className="tracker-asset-row is-video">
        <span className="tracker-kicker">Voice recording</span>
        <div className="tracker-asset-preview">
          {audio ? (
            <TrackerAudioPlayer src={audio} />
          ) : (
            <em>
              {requestNote
                ? `Asked for a new recording. ${requestNote}`
                : 'Waiting for the voice recording.'}
            </em>
          )}
        </div>
        {audio ? (
          <div className="tracker-asset-actions">
            <button type="button" className="btn btn-secondary btn-sm" disabled={downloading} onClick={downloadVoice}>
              {downloading ? 'Downloading…' : 'Download'}
            </button>
            {video || asking ? null : (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAsking(true)}>
                Request again
              </button>
            )}
          </div>
        ) : null}
      </div>
      {asking ? (
        <form className="tracker-voice-request" onSubmit={requestAgain}>
          <input
            className="form-control"
            value={note}
            placeholder="Why is a new recording needed?"
            maxLength={500}
            onChange={(event) => setNote(event.target.value)}
          />
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !note.trim()}>
            {busy ? 'Sending…' : 'Send'}
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setAsking(false); setNote('') }}>
            Cancel
          </button>
        </form>
      ) : null}
    </div>
  )
}

function VideoAssetRow({ card, value, onSave, weekContext }) {
  const [uploading, setUploading] = useState(false)
  const [progress, setProgress] = useState(0)
  const [sharing, setSharing] = useState(false)
  const fileRef = useRef(null)
  const { token, clientId, year, month, week, toast, onWeekUpdate } = weekContext || {}
  const playable = playableVideoUrl(value)
  const reviewState = String(card.review_state || '')
  const comments = Array.isArray(card.review_comments) ? card.review_comments : []

  async function handleUpload(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || !token || !clientId) return
    if (file.size > 5 * 1024 * 1024 * 1024) {
      toast('File is larger than 5 GB.', 'error')
      return
    }
    setUploading(true)
    setProgress(0)
    try {
      const result = await api.uploadWeeklyTrackerFile(
        token,
        { clientId, year, month, week, cardId: card.id, target: 'video_url' },
        file,
        setProgress,
      )
      if (onWeekUpdate) onWeekUpdate(result)
      else if (result.file?.url) onSave(result.file.url)
      toast('Video uploaded', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setUploading(false)
      setProgress(0)
    }
  }

  async function shareVideo() {
    if (!token || !clientId || sharing) return
    setSharing(true)
    try {
      const result = await api.shareTrackerVideo(token, {
        clientId, year, month, week, cardId: card.id,
      })
      onWeekUpdate?.(result)
      toast(reviewState === 'changes' ? 'Shared again' : 'Shared with the client', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSharing(false)
    }
  }

  const canShare = Boolean(playable) && reviewState !== 'shared' && reviewState !== 'approved'
  const showReview = reviewState === 'changes' || reviewState === 'shared' || reviewState === 'approved' || comments.length > 0

  return (
    <>
      <div className="tracker-asset-row is-video" data-tracker-section="video">
        <span className="tracker-kicker">Video file</span>
        <div className="tracker-asset-preview">
          {uploading ? (
            <div className="tracker-upload">
              <div className="tracker-upload-bar" aria-hidden="true">
                <span style={{ width: `${progress}%` }} />
              </div>
              <em>Uploading {progress}%</em>
            </div>
          ) : playable ? (
            <video className="tracker-review-player" src={playable} controls preload="metadata" />
          ) : (
            <em>{value ? 'This link cannot play in the app. Upload the video file.' : 'Upload the video file. It is stored in the bucket, not Drive.'}</em>
          )}
        </div>
        <div className="tracker-asset-actions">
          <button type="button" className="btn btn-secondary btn-sm" disabled={uploading} onClick={() => fileRef.current?.click()}>
            Upload video
          </button>
          {canShare ? (
            <button type="button" className="btn btn-primary btn-sm" disabled={uploading || sharing} onClick={shareVideo}>
              {sharing ? 'Sharing…' : reviewState === 'changes' ? 'Share again' : 'Share with doctor'}
            </button>
          ) : null}
        </div>
        <input ref={fileRef} type="file" accept={VIDEO_ACCEPT} hidden onChange={handleUpload} />
      </div>
      {showReview ? (
        <div className="tracker-change-request">
          <span className="tracker-kicker">
            {reviewState === 'changes' ? 'Changes requested' : reviewState === 'approved' ? 'Approved' : 'Client review'}
          </span>
          {reviewState === 'changes' ? (
            <p>The client asked for changes. The notes are below. Upload the new cut, then share it again.</p>
          ) : null}
          {reviewState === 'shared' ? <p>Shared with the client. Their comments will show here.</p> : null}
          {reviewState === 'approved' ? <p>The client approved this video.</p> : null}
          <ReviewCommentList comments={comments} />
        </div>
      ) : null}
    </>
  )
}

function Timeline({ card, onSelectStage, selectedId = '' }) {
  const stages = stageList(card.type)
  const current = Math.max(0, stages.findIndex((s) => s.id === card.stage))
  const progress = stages.length <= 1 ? 1 : current / (stages.length - 1)
  return (
    <div className="tracker-timeline" style={{ '--tracker-steps': String(stages.length) }}>
      <div className="tracker-timeline-track">
        <div className="tracker-timeline-fill" style={{ width: `${progress * 100}%` }} />
      </div>
      <div className="tracker-timeline-steps">
        {stages.map((stage, index) => (
          <button
            type="button"
            key={stage.id}
            className={`tracker-timeline-step${index <= current ? ' is-done' : ''}${index === current ? ' is-current' : ''}${stage.id === selectedId ? ' is-selected' : ''}`}
            aria-current={stage.id === selectedId ? 'true' : undefined}
            onClick={() => onSelectStage?.(stage.id)}
          >
            <span className="tracker-timeline-dot" />
            <small>{stage.label}</small>
          </button>
        ))}
      </div>
    </div>
  )
}

function StageTick({ done }) {
  return (
    <span className={`tracker-stage-tick${done ? ' is-done' : ''}`} aria-label={done ? 'Completed' : 'Not completed'}>
      <i className="fa-solid fa-check" aria-hidden="true" />
    </span>
  )
}

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

function ReviewCommentList({ comments }) {
  const rows = Array.isArray(comments) ? comments : []
  if (!rows.length) return null
  return (
    <ul className="client-review-list">
      {rows.map((row) => (
        <li key={row.id}>
          <strong>{formatClock(row.timestamp_seconds)}</strong>
          <span>{row.text}</span>
        </li>
      ))}
    </ul>
  )
}

function StagePanel({ title, done, children }) {
  return (
    <section className="tracker-stage-panel">
      <div className="tracker-stage-panel-head">
        <span className="tracker-kicker">{title}</span>
        <StageTick done={done} />
      </div>
      {children}
    </section>
  )
}

function CollapsedBlock({ title, count, children }) {
  const [open, setOpen] = useState(false)
  return (
    <section className={`tracker-section tracker-card-history${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="tracker-history-toggle"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <h3 className="tracker-kicker">{title}</h3>
        <em>{count ? String(count) : 'None'}</em>
        <span className="tracker-icon-btn" aria-hidden="true">
          <i className={`fa-solid fa-chevron-${open ? 'up' : 'down'}`} />
        </span>
      </button>
      {open ? children : null}
    </section>
  )
}

function defaultVideoTab(card) {
  const stage = card?.stage || 'planned'
  if (stage === 'planned') return 'script_generated'
  return stage
}

function ConfirmChecklist({ card }) {
  const checks = confirmChecklist(card)
  if (!checks.length) return null
  return (
    <ul className="tracker-stage-checklist">
      {checks.map((row) => (
        <li key={row.id} className={row.done ? 'is-done' : 'is-missing'}>
          <i className={`fa-solid ${row.done ? 'fa-check' : 'fa-xmark'}`} aria-hidden="true" />
          <span>{row.label}</span>
        </li>
      ))}
    </ul>
  )
}

function stopToggle(event) {
  event.stopPropagation()
}

function DelayProofNote({ card, proofRequired = false }) {
  if (!hasDelayProof(card, proofRequired)) return null
  const proofs = card.delay_proofs || []
  return (
    <div className="delay-proof-note">
      <strong>Delay reason</strong>
      <p>{card.delay_reason}</p>
      <ul>
        {proofs.map((file) => (
          <li key={file.id || file.url}>
            <a href={file.url} target="_blank" rel="noreferrer">
              {file.name || 'Proof'}
            </a>
          </li>
        ))}
      </ul>
    </div>
  )
}

function VideoEditFields({ card, weekContext, onChange, lockEditor = false }) {
  if (!isVideoCard(card.type)) return null
  const editors = weekContext?.editors || []
  const dates = weekContext?.weekDates || calendarWeekDates()
  const editorName = editors.find((row) => row.id === card.editor_id)?.name || card.editor_id || 'Unassigned'
  return (
    <div className="tracker-edit-fields" onClick={stopToggle}>
      {lockEditor ? (
        <div className="tracker-assign-field">
          <span className="tracker-kicker">Editor</span>
          <div className="tracker-assign-strip">
            <span className="tracker-assign-cell is-on">{editorName}</span>
          </div>
        </div>
      ) : (
        <div className="tracker-assign-field">
          <span className="tracker-kicker">Editor</span>
          <div className="tracker-assign-strip" role="listbox" aria-label="Editor">
            <button
              type="button"
              role="option"
              aria-selected={!card.editor_id}
              className={`tracker-assign-cell${!card.editor_id ? ' is-on' : ''}`}
              onClick={() => onChange({ ...card, editor_id: '', editor_overridden: true })}
            >
              Unassigned
            </button>
            {editors.map((editor) => (
              <button
                type="button"
                role="option"
                key={editor.id}
                aria-selected={card.editor_id === editor.id}
                className={`tracker-assign-cell${card.editor_id === editor.id ? ' is-on' : ''}`}
                onClick={() => onChange({ ...card, editor_id: editor.id, editor_overridden: true })}
              >
                {editor.name}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="tracker-assign-field">
        <span className="tracker-kicker">Edit date</span>
        <div className="tracker-day-strip" role="listbox" aria-label="Edit date">
          {dates.map((day) => {
            const value = isoDate(day)
            const on = card.planned_edit_date === value
            return (
              <button
                type="button"
                role="option"
                key={value}
                aria-selected={on}
                className={`tracker-day-cell${on ? ' is-on' : ''}`}
                onClick={() => onChange({ ...card, planned_edit_date: on ? '' : value })}
              >
                <small>{day.toLocaleDateString('en-GB', { weekday: 'short' })}</small>
                <strong>{day.getDate()}</strong>
              </button>
            )
          })}
        </div>
      </div>
      {card.edit_hours ? <em className="tracker-edit-hours">{card.edit_hours}h</em> : null}
    </div>
  )
}

function TemplateMessageButton({ card, clientName, toast }) {
  const [open, setOpen] = useState(false)
  const wrapRef = useRef(null)
  const message = templateKind(card) ? templateMessage(card, clientName) : ''

  useEffect(() => {
    if (!open) return undefined
    function onPointerDown(event) {
      if (!wrapRef.current?.contains(event.target)) setOpen(false)
    }
    function onKeyDown(event) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  if (!message) return null

  async function copyMessage() {
    try {
      await navigator.clipboard.writeText(message)
      toast?.('Message copied', 'success')
    } catch {
      toast?.('Could not copy the message', 'error')
    }
  }

  return (
    <div className="tracker-template" ref={wrapRef}>
      <button
        type="button"
        className={`btn btn-secondary${open ? ' is-on' : ''}`}
        onClick={() => setOpen((value) => !value)}
      >
        Template message
      </button>
      {open ? (
        <div className="tracker-template-card" role="dialog" aria-label="Template message">
          <div className="tracker-template-head">
            <strong>Template message</strong>
            <button type="button" className="btn btn-primary btn-sm" onClick={copyMessage}>
              Copy
            </button>
          </div>
          <pre>{message}</pre>
        </div>
      ) : null}
    </div>
  )
}

function DeleteCardButton({ onDelete }) {
  if (!onDelete) return null
  return (
    <button
      type="button"
      className="tracker-icon-btn is-danger"
      data-tip="Remove"
      onClick={(event) => {
        event.stopPropagation()
        onDelete()
      }}
    >
      <i className="fa-solid fa-xmark" />
    </button>
  )
}

export default function TrackerCard({
  card,
  languages,
  weekContext,
  scriptedItems = [],
  scriptBusy = false,
  onPickScript,
  onSaveScriptText,
  onSaveManualScript,
  onChange,
  onDelete,
  variant = 'full',
}) {
  const editorView = variant === 'editor'
  const useVideoTabs = isVideoCard(card.type) && !editorView
  const nextLabel = nextStageLabel(card)
  const nextSection = nextStageSection(card)
  const cardRef = useRef(null)
  const [selectedTab, setSelectedTab] = useState(() => defaultVideoTab(card))
  const tabGate = useRef({
    tab: defaultVideoTab(card),
    done: stageCheckpointDone(card, defaultVideoTab(card)),
    videoDone: stageCheckpointDone(card, 'video_edited'),
  })

  useEffect(() => {
    if (!useVideoTabs) return undefined
    const shared = selectedTab === 'audio_generated' || selectedTab === 'video_edited'
    const done = stageCheckpointDone(card, selectedTab)
    const videoDone = stageCheckpointDone(card, 'video_edited')
    const sameTab = tabGate.current.tab === selectedTab
    const wasDone = sameTab ? tabGate.current.done : done
    const wasVideoDone = tabGate.current.videoDone
    tabGate.current = { tab: selectedTab, done, videoDone }
    if (shared) {
      if (!wasVideoDone && videoDone) {
        const stages = stageList(card.type).map((row) => row.id)
        const next = stages[stages.indexOf('video_edited') + 1]
        if (next) {
          const nextDone = stageCheckpointDone(card, next)
          tabGate.current = { tab: next, done: nextDone, videoDone }
          setSelectedTab(next)
        }
      }
      return undefined
    }
    if (wasDone || !done) return undefined
    const stages = stageList(card.type).map((row) => row.id)
    const next = stages[stages.indexOf(selectedTab) + 1]
    if (!next || next === selectedTab) return undefined
    tabGate.current = {
      tab: next,
      done: stageCheckpointDone(card, next),
      videoDone,
    }
    setSelectedTab(next)
    return undefined
  }, [card, selectedTab, useVideoTabs])

  function selectVideoTab(stageId) {
    tabGate.current = {
      tab: stageId,
      done: stageCheckpointDone(card, stageId),
      videoDone: stageCheckpointDone(card, 'video_edited'),
    }
    setSelectedTab(stageId)
  }

  function saveAsset(key, url) {
    const assets = { ...(card.assets || {}), [key]: url }
    onChange(maybeAdvanceStage({ ...card, assets }))
  }

  function confirmLinkShared() {
    const doneId = completeStageId(card.type)
    if ((card.stage || '') === doneId) return
    onChange({ ...card, stage: doneId })
  }

  function handleSelectStage(stageId) {
    if (useVideoTabs) {
      selectVideoTab(stageId)
      return
    }
    if (stageId === completeStageId(card.type)) {
      confirmLinkShared()
      return
    }
    scrollToSection(sectionForStage(card, stageId))
  }

  const videoStages = stageList(card.type).map((row) => row.id)
  const sharedVideoTab = selectedTab === 'audio_generated' || selectedTab === 'video_edited'
  const nextVideoTab = sharedVideoTab
    ? (videoStages[videoStages.indexOf('video_edited') + 1] || null)
    : (videoStages[videoStages.indexOf(selectedTab) + 1] || null)
  const nextVideoLabel = stageList(card.type).find((row) => row.id === nextVideoTab)?.label || null

  function handleNextClick() {
    if (useVideoTabs) {
      if (nextVideoTab) selectVideoTab(nextVideoTab)
      return
    }
    if (nextStageId(card) === completeStageId(card.type)) {
      confirmLinkShared()
      return
    }
    scrollToSection(nextSection)
  }

  function handleDestinationsChange(nextCard) {
    onChange(maybeAdvanceStage({
      ...nextCard,
      live_posts: livePostsAfterDestChange(card, nextCard),
    }))
  }

  function scrollToSection(sectionId) {
    if (!sectionId || !cardRef.current) return
    const el = cardRef.current.querySelector(`[data-tracker-section="${sectionId}"]`)
    if (!el) return
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    el.classList.remove('tracker-section-flash')
    void el.offsetWidth
    el.classList.add('tracker-section-flash')
    window.setTimeout(() => el.classList.remove('tracker-section-flash'), 1300)
  }

  function renderVideoPanel() {
    const tab = selectedTab === 'audio_generated' ? 'video_edited' : selectedTab
    const title = tab === 'video_edited' && (selectedTab === 'audio_generated' || selectedTab === 'video_edited')
      ? 'Audio received / Video edited'
      : (stageList(card.type).find((row) => row.id === tab)?.label || 'Step')
    const done = selectedTab === 'audio_generated'
      ? stageCheckpointDone(card, 'audio_generated') && stageCheckpointDone(card, 'video_edited')
      : stageCheckpointDone(card, tab)

    let body = null
    if (tab === 'planned') {
      body = <p className="tracker-hint">Next is the script. Open Script generated to add it.</p>
    } else if (tab === 'script_generated') {
      body = (
        <TrackerScriptSlot
          card={card}
          scriptedItems={scriptedItems}
          busy={scriptBusy}
          onPick={onPickScript}
          onSaveEdit={onSaveScriptText}
          onSaveManual={onSaveManualScript}
        />
      )
    } else if (tab === 'yt_metadata_generated') {
      body = <TrackerYtMetadata card={card} weekContext={weekContext} onChange={onChange} />
    } else if (tab === 'video_edited') {
      body = (
        <>
          <p className="tracker-hint">Upload the cut, then share it so the client can review it.</p>
          <VideoAssetRow
            card={card}
            value={card.assets?.video_url}
            onSave={(url) => saveAsset('video_url', url)}
            weekContext={weekContext}
          />
        </>
      )
    } else if (tab === 'shared_with_doctor') {
      body = (
        <>
          <ReviewCommentList comments={card.review_comments} />
          <TrackerNotes
            title={`From the ${audienceNoun(weekContext)}`}
            hint={`Photos or files the ${audienceNoun(weekContext)} gave us for this one.`}
            section="doctor"
            card={card}
            languages={languages}
            weekContext={weekContext}
            onWeekUpdate={weekContext.onWeekUpdate}
            showDoctorFiles
          />
        </>
      )
    } else if (tab === 'posted') {
      body = (
        <>
          <TrackerPublishVideo card={card} weekContext={weekContext} onChange={onChange} />
          <TrackerDestinations
            card={card}
            languages={languages}
            onChange={handleDestinationsChange}
            postingMix={weekContext.postingMix}
            languageLabels={weekContext.languageLabels}
          />
        </>
      )
    } else if (isLinkSharedStage(tab) || tab === COMPLETE_STAGE) {
      const complete = stageCheckpointDone(card, tab)
      body = (
        <>
          <ConfirmChecklist card={card} />
          <div className="tracker-stage-confirm">
            <button
              type="button"
              className="btn btn-primary"
              onClick={confirmLinkShared}
              disabled={complete}
            >
              {complete ? 'Completed' : 'Confirm link shared'}
            </button>
          </div>
        </>
      )
    } else {
      body = (
        <div data-tracker-section="notes">
          <TrackerNotes
            title="Notes"
            hint="Notes for this step."
            section="feedback"
            card={card}
            languages={languages}
            weekContext={weekContext}
            onWeekUpdate={weekContext.onWeekUpdate}
          />
        </div>
      )
    }

    return (
      <StagePanel title={title} done={done}>
        {body}
      </StagePanel>
    )
  }

  const status = cardStatus(card, weekContext)
  const stateClass = ` is-status-${status.id}`

  function toggleCollapsed() {
    onChange({ ...card, collapsed: !card.collapsed })
  }

  function handleTitleToggle(event) {
    if (event.target.closest('.tracker-title-input, .btn, .tracker-icon-btn, .tracker-head-actions')) return
    toggleCollapsed()
  }

  function handleTitleKeyDown(event) {
    if (event.key !== 'Enter' && event.key !== ' ') return
    if (event.target.closest('input, textarea, .btn, .tracker-icon-btn, .tracker-head-actions')) return
    event.preventDefault()
    toggleCollapsed()
  }

  if (card.collapsed) {
    return (
      <div className={`tracker-type-card is-collapsed${stateClass}`}>
        <div
          className="tracker-collapsed-main"
          role="button"
          tabIndex={0}
          aria-expanded="false"
          onClick={toggleCollapsed}
          onKeyDown={handleTitleKeyDown}
        >
          <span className={`tracker-pill ${TYPE_PILL[card.type]}`}>{TYPE_LABELS[card.type]}</span>
          <strong className="tracker-collapsed-title">{card.title || 'Untitled'}</strong>
          <StatusBadge card={card} weekContext={weekContext} />
          {card.review_state === 'changes' ? <span className="tracker-pill tracker-pill-blue">Changes requested</span> : null}
          {hasDelayProof(card, weekContext?.delayProofRequired) ? <span className="tracker-pill tracker-pill-delay">Delay noted</span> : null}
          <span className="tracker-icon-btn" data-tip="Expand" aria-hidden="true">
            <i className="fa-solid fa-chevron-down" />
          </span>
        </div>
        <div className="tracker-head-actions" onClick={stopToggle}>
          <DidNotTrackButton card={card} onChange={onChange} />
          <DeleteCardButton onDelete={onDelete} />
        </div>
      </div>
    )
  }

  return (
    <article ref={cardRef} className={`tracker-expanded-card${stateClass}`}>
      <header
        className="tracker-expanded-head"
        onClick={handleTitleToggle}
        onKeyDown={handleTitleKeyDown}
      >
        <span className={`tracker-pill ${TYPE_PILL[card.type]}`}>{TYPE_LABELS[card.type]}</span>
        <StatusBadge card={card} weekContext={weekContext} />
        {card.review_state === 'changes' ? <span className="tracker-pill tracker-pill-blue">Changes requested</span> : null}
        <input
          className="tracker-title-input"
          value={card.title || ''}
          placeholder="What's this one about?"
          onClick={stopToggle}
          onChange={(e) => onChange({ ...card, title: e.target.value })}
        />
        <div className="tracker-head-actions" onClick={stopToggle}>
          <button type="button" className="tracker-icon-btn" data-tip="Collapse" onClick={toggleCollapsed}>
            <i className="fa-solid fa-chevron-up" />
          </button>
          {editorView ? null : (
            <>
              <DidNotTrackButton card={card} onChange={onChange} />
              <DeleteCardButton onDelete={onDelete} />
            </>
          )}
        </div>
      </header>

      {editorView ? null : <DelayProofNote card={card} proofRequired={weekContext?.delayProofRequired} />}

      <div className="tracker-stage-block">
        <VideoEditFields
          card={card}
          weekContext={weekContext}
          onChange={onChange}
          lockEditor={editorView}
        />
        {editorView ? null : (
          <>
            <Timeline
              card={card}
              selectedId={useVideoTabs ? selectedTab : ''}
              onSelectStage={handleSelectStage}
            />
            <div className="tracker-next-row">
              <div>
                <strong>Next: {(useVideoTabs ? nextVideoLabel : nextLabel) || 'Done'}</strong>
                <p className="tracker-current-stage">Current stage: {(card.stage || 'planned').replace(/_/g, ' ')}</p>
              </div>
              <div className="tracker-next-actions">
                <TemplateMessageButton
                  card={card}
                  clientName={weekContext?.clientName}
                  toast={weekContext?.toast}
                />
                {(useVideoTabs ? nextVideoLabel : nextLabel) && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={handleNextClick}
                  >
                    {(useVideoTabs ? nextVideoLabel : nextLabel)} →
                  </button>
                )}
              </div>
            </div>
          </>
        )}
        {isVideoCard(card.type) ? (
          <div className="tracker-asset-list">
            <VoiceAssetRow card={card} weekContext={weekContext} />
          </div>
        ) : null}
        {useVideoTabs ? renderVideoPanel() : null}
        {isVideoCard(card.type) && !useVideoTabs && (
          <div className="tracker-asset-list">
            <VideoAssetRow
              card={card}
              value={card.assets?.video_url}
              onSave={(url) => saveAsset('video_url', url)}
              weekContext={weekContext}
            />
          </div>
        )}
      </div>

      {editorView || card.type !== 'static_post' ? null : (
        <div data-tracker-section="generate">
          <TrackerStaticGenerate
            card={card}
            weekContext={weekContext}
            onChange={(next) => onChange(maybeAdvanceStage(next))}
          />
        </div>
      )}

      {editorView || card.type !== 'paid_ads' ? null : (
        <PaidAdsSteps card={card} onChange={onChange} />
      )}

      {useVideoTabs ? (
        <div data-tracker-section="notes">
          <CollapsedBlock title="Feedback" count={(card.feedback_notes || []).length}>
            <TrackerNotes
              title="Feedback"
              hint="Type 2:30 the broll is wrong and the timecode is picked up automatically."
              section="feedback"
              card={card}
              languages={languages}
              weekContext={weekContext}
              onWeekUpdate={weekContext.onWeekUpdate}
            />
          </CollapsedBlock>
          <CollapsedBlock title="Editor notes" count={(card.editor_notes || []).length}>
            <TrackerNotes
              title="Editor notes"
              hint="Simple back-and-forth between internal and the editor for this video."
              section="editor"
              card={card}
              languages={languages}
              weekContext={weekContext}
              onWeekUpdate={weekContext.onWeekUpdate}
            />
          </CollapsedBlock>
        </div>
      ) : null}
      {!useVideoTabs && (isVideoCard(card.type) || card.type === 'paid_ads') ? (
        <TrackerNotes
          title="Feedback"
          hint={card.type === 'paid_ads'
            ? 'Notes from the ads review, spend check, or client call.'
            : 'Type 2:30 the broll is wrong and the timecode is picked up automatically.'}
          section="feedback"
          card={card}
          languages={languages}
          weekContext={weekContext}
          onWeekUpdate={weekContext.onWeekUpdate}
        />
      ) : null}
      {!useVideoTabs && isVideoCard(card.type) ? (
        <div data-tracker-section="editor">
          <TrackerNotes
            title="Editor notes"
            hint="Simple back-and-forth between internal and the editor for this video."
            section="editor"
            card={card}
            languages={languages}
            weekContext={weekContext}
            onWeekUpdate={weekContext.onWeekUpdate}
          />
        </div>
      ) : null}
      {editorView || useVideoTabs ? null : (
        <div data-tracker-section="doctor">
          <TrackerNotes
            title={`From the ${audienceNoun(weekContext)}`}
            hint={`Photos or files the ${audienceNoun(weekContext)} gave us for this one.`}
            section="doctor"
            card={card}
            languages={languages}
            weekContext={weekContext}
            onWeekUpdate={weekContext.onWeekUpdate}
            showDoctorFiles
          />
        </div>
      )}

      {editorView || card.type === 'paid_ads' || useVideoTabs ? null : (
        <div data-tracker-section="destinations">
          <TrackerDestinations
            card={card}
            languages={languages}
            onChange={handleDestinationsChange}
            postingMix={weekContext.postingMix}
            languageLabels={weekContext.languageLabels}
          />
          {card.type === 'static_post' || card.type === 'blog' ? (
            <div className="tracker-stage-confirm-block">
              <ConfirmChecklist card={card} />
              <div className="tracker-stage-confirm">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={confirmLinkShared}
                  disabled={stageCheckpointDone(card, COMPLETE_STAGE)}
                >
                  {stageCheckpointDone(card, COMPLETE_STAGE) ? 'Completed' : 'Confirm link shared'}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      )}

      {editorView ? null : <TrackerCardHistory card={card} />}
    </article>
  )
}
