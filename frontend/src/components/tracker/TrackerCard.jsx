import { useEffect, useRef, useState } from 'react'
import api from '../../api'
import TrackerCardHistory from './TrackerCardHistory'
import TrackerDestinations from './TrackerDestinations'
import TrackerNotes from './TrackerNotes'
import TrackerPublishVideo from './TrackerPublishVideo'
import TrackerScriptSlot from './TrackerScriptSlot'
import TrackerStaticGenerate from './TrackerStaticGenerate'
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
  plugPublicShareUrl,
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

function isDriveLink(url) {
  return /drive\.google\.com|docs\.google\.com/i.test(String(url || ''))
}

function VideoAssetRow({ card, value, onSave, weekContext }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value || '')
  const [uploading, setUploading] = useState(false)
  const [startingTransfer, setStartingTransfer] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [copied, setCopied] = useState(false)
  const fileRef = useRef(null)
  const { token, clientId, year, month, week, toast, onWeekUpdate, reloadWeek } = weekContext || {}
  const shareUrl = plugPublicShareUrl({
    shareUrl: card.assets?.public_share_url,
    token: card.assets?.public_share_token,
  })
  const transferStatus = String(card.assets?.video_transfer_status || '').trim()
  const transferPercent = Math.max(0, Math.min(100, Number(card.assets?.video_transfer_percent || 0)))
  const transferMs = Number(card.assets?.video_transfer_ms || 0)
  const transferError = String(card.assets?.video_transfer_error || '').trim()
  const transferring = transferStatus === 'transferring' || startingTransfer
  const transferFailed = transferStatus === 'failed' || transferStatus === 'cancelled'
  const playable = Boolean(value) && !isDriveLink(value)
  const sourceHint = String(card.assets?.video_source_url || (isDriveLink(value) ? value : '') || '').trim()

  useEffect(() => {
    if (transferStatus !== 'transferring' || !reloadWeek) return undefined
    const tick = window.setInterval(() => {
      reloadWeek().catch(() => {})
    }, 1500)
    return () => window.clearInterval(tick)
  }, [transferStatus, reloadWeek])

  async function handleUpload(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || !token || !clientId) return
    setUploading(true)
    try {
      const result = await api.uploadWeeklyTrackerFile(
        token,
        { clientId, year, month, week, cardId: card.id, target: 'video_url' },
        file,
      )
      if (onWeekUpdate) onWeekUpdate(result)
      else if (result.file?.url) onSave(result.file.url)
      toast(result.share_url ? 'Video uploaded — public link ready' : 'Video uploaded', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setUploading(false)
    }
  }

  async function saveDriveOrLink() {
    const next = draft.trim()
    if (!next) return
    if (!token || !clientId) {
      onSave(next)
      setEditing(false)
      return
    }
    if (!isDriveLink(next) && !/^https?:\/\//i.test(next)) {
      toast('Paste a full https link', 'error')
      return
    }
    setEditing(false)
    setStartingTransfer(true)
    try {
      const result = await api.ingestTrackerDriveVideo(token, {
        clientId,
        year,
        month,
        week,
        cardId: card.id,
        driveUrl: next,
      })
      onWeekUpdate?.(result)
      toast(
        result.share_url
          ? 'Copy started — public link ready. Video will play when the copy finishes.'
          : 'Copy started in the background',
        'success',
      )
    } catch (err) {
      toast(err.message, 'error')
      onSave(next)
    } finally {
      setStartingTransfer(false)
    }
  }

  async function copyShareLink() {
    let link = shareUrl
    if (!link && token && clientId && (playable || transferring)) {
      setSharing(true)
      try {
        if (playable) {
          const result = await api.shareTrackerVideo(token, {
            clientId, year, month, week, cardId: card.id,
          })
          onWeekUpdate?.(result)
          link = plugPublicShareUrl({
            shareUrl: result.share_url,
            token: result.share_token || card.assets?.public_share_token,
          })
        }
      } catch (err) {
        toast(err.message, 'error')
        setSharing(false)
        return
      } finally {
        setSharing(false)
      }
    }
    link = plugPublicShareUrl({
      shareUrl: link,
      token: card.assets?.public_share_token,
    })
    if (!link) {
      toast('Public link is not ready yet', 'error')
      return
    }
    try {
      await navigator.clipboard.writeText(link)
      setCopied(true)
      toast('Public review link copied', 'success')
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      toast(link, 'info')
    }
  }

  async function shareWithDoctor() {
    if (!token || !clientId || !playable) return
    setSharing(true)
    try {
      const result = await api.shareTrackerVideo(token, {
        clientId, year, month, week, cardId: card.id,
      })
      onWeekUpdate?.(result)
      const link = plugPublicShareUrl({
        shareUrl: result.share_url,
        token: result.share_token || card.assets?.public_share_token,
      })
      if (link) {
        try {
          await navigator.clipboard.writeText(link)
        } catch {
          /* ignore */
        }
      }
      toast(link ? 'Shared — public link copied' : 'Marked as shared with the doctor', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSharing(false)
    }
  }

  async function cancelTransfer() {
    if (!token || !clientId || cancelling) return
    setCancelling(true)
    try {
      const result = await api.cancelTrackerDriveTransfer(token, {
        clientId,
        year,
        month,
        week,
        cardId: card.id,
      })
      onWeekUpdate?.(result)
      toast('Drive copy cancelled — paste the link again or upload the file', 'info')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setCancelling(false)
    }
  }

  async function retryDriveTransfer() {
    const next = sourceHint || draft.trim()
    if (!next || !isDriveLink(next)) {
      setDraft(next || '')
      setEditing(true)
      return
    }
    setDraft(next)
    setStartingTransfer(true)
    try {
      const result = await api.ingestTrackerDriveVideo(token, {
        clientId,
        year,
        month,
        week,
        cardId: card.id,
        driveUrl: next,
      })
      onWeekUpdate?.(result)
      toast('Retry started — public link stays the same while Plug copies the file', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setStartingTransfer(false)
    }
  }

  if (uploading) {
    return (
      <div className="tracker-asset-row is-video is-uploading" data-tracker-section="video">
        <span className="tracker-kicker">Video for the {audienceNoun(weekContext)}</span>
        <div className="tracker-transfer-progress" role="status" aria-live="polite">
          <div className="tracker-transfer-progress-meta">
            <span>Uploading</span>
            <i className="fa-solid fa-spinner fa-spin" />
          </div>
          <div className="tracker-transfer-progress-track is-indeterminate" role="progressbar">
            <span />
          </div>
        </div>
      </div>
    )
  }

  if (editing) {
    return (
      <div className="tracker-asset-row is-editing" data-tracker-section="video">
        <span className="tracker-kicker">Video for the {audienceNoun(weekContext)}</span>
        <input className="form-control" autoFocus value={draft} placeholder="Paste Drive URL" onChange={(e) => setDraft(e.target.value)} />
        <button type="button" className="btn btn-primary btn-sm" onClick={saveDriveOrLink}>Save</button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setDraft(value || ''); setEditing(false) }}>Cancel</button>
      </div>
    )
  }

  const fileLabel = playable
    ? value
    : transferFailed
      ? (transferError || 'Drive copy failed — paste again or upload the file')
      : value
        ? value
        : 'Not added yet — paste a Drive link or upload'

  return (
    <div className={`tracker-asset-row is-video${transferring ? ' is-uploading' : ''}`} data-tracker-section="video">
      <div className="tracker-video-block">
        <div className="tracker-video-head">
          <span className="tracker-kicker">Video for the {audienceNoun(weekContext)}</span>
          {playable && transferMs > 0 ? (
            <span className="tracker-hint">Copied in {(transferMs / 1000).toFixed(1)}s</span>
          ) : null}
        </div>
        {transferring ? (
          <div className="tracker-transfer-progress" role="status" aria-live="polite">
            <div className="tracker-transfer-progress-meta">
              <span>
                {startingTransfer
                  ? 'Starting Drive copy…'
                  : transferPercent >= 99
                    ? 'Finalizing in Plug storage…'
                    : 'Copying from Drive in the background'}
              </span>
              <strong>{startingTransfer ? 1 : transferPercent}%</strong>
            </div>
            <div
              className="tracker-transfer-progress-track"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={startingTransfer ? 1 : transferPercent}
              role="progressbar"
            >
              <span style={{ width: `${startingTransfer ? 1 : transferPercent}%` }} />
            </div>
            <p className="tracker-hint">
              If this stays stuck, cancel and paste the Drive link again, or upload the file.
            </p>
          </div>
        ) : (
          <em className="tracker-video-file" title={fileLabel}>{fileLabel}</em>
        )}
        <div className="tracker-video-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => { setDraft(sourceHint || value || ''); setEditing(true) }}
          >
            Paste link
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => fileRef.current?.click()}>
            Upload from computer
          </button>
          {shareUrl ? (
            <button type="button" className="btn btn-secondary btn-sm" disabled={sharing} onClick={copyShareLink}>
              {copied ? 'Copied' : transferring ? 'Copy Plug link (preparing)' : 'Copy public link'}
            </button>
          ) : null}
          {playable && card.review_state !== 'shared' && card.review_state !== 'approved' ? (
            <button type="button" className="btn btn-primary btn-sm" disabled={sharing} onClick={shareWithDoctor}>
              Share with doctor
            </button>
          ) : null}
          {transferring ? (
            <button type="button" className="btn btn-secondary btn-sm" disabled={cancelling} onClick={cancelTransfer}>
              {cancelling ? 'Cancelling…' : 'Cancel copy'}
            </button>
          ) : null}
          {transferFailed && sourceHint ? (
            <button type="button" className="btn btn-secondary btn-sm" disabled={startingTransfer} onClick={retryDriveTransfer}>
              Retry Drive copy
            </button>
          ) : null}
        </div>
      </div>
      <input ref={fileRef} type="file" accept={VIDEO_ACCEPT} hidden onChange={handleUpload} />
    </div>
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
          <p className="tracker-hint">Adding a video marks Audio received and Video edited.</p>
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
