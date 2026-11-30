import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'
import api from '../api'
import { loadDraftLibrary, saveDraftLibrary } from '../utils/videoDraftStore'
import {
  dayKeyFromScheduledAt,
  inputToScheduledAt,
  IST_SCHEDULE_HINT,
  istTodayKey,
  parseIstWallClock,
  scheduledAtToInput,
  toIstInputValue,
} from '../utils/istSchedule'
import './ClientVideoCalendar.css'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function startOfMonth(d) {
  return new Date(d.getFullYear(), d.getMonth(), 1)
}

function addMonths(d, n) {
  return new Date(d.getFullYear(), d.getMonth() + n, 1)
}

function dayKey(d) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function parseWhen(raw) {
  return parseIstWallClock(raw) || (() => {
    if (!raw) return null
    const d = new Date(raw)
    return Number.isNaN(d.getTime()) ? null : d
  })()
}

function fmtNum(n) {
  const v = Number(n) || 0
  if (v >= 1e6) return `${(v / 1e6).toFixed(1)}M`
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)}K`
  return String(Math.round(v))
}

function buildMonthCells(cursor) {
  const first = startOfMonth(cursor)
  // Monday-first grid
  const mondayOffset = (first.getDay() + 6) % 7
  const gridStart = new Date(first)
  gridStart.setDate(first.getDate() - mondayOffset)
  const cells = []
  for (let i = 0; i < 42; i += 1) {
    const d = new Date(gridStart)
    d.setDate(gridStart.getDate() + i)
    cells.push(d)
  }
  return cells
}

export default function ClientVideoCalendar() {
  const { clientId } = useParams()
  const { token, user } = useAuth()
  const { confirm } = useUI()
  const who = (user?.clients || []).find((c) => c.id === clientId || c.client_id === clientId)?.name || 'Your account'

  const [cursor, setCursor] = useState(() => startOfMonth(new Date()))
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [items, setItems] = useState([])
  const [library, setLibrary] = useState(null)
  const [editing, setEditing] = useState(null) // scheduled item
  const [editTime, setEditTime] = useState('')
  const [saving, setSaving] = useState(false)
  const [hover, setHover] = useState(null) // { item, x, y }
  const hoverCloseRef = useRef(null)
  const openHover = useCallback((item, el) => {
    if (hoverCloseRef.current) { clearTimeout(hoverCloseRef.current); hoverCloseRef.current = null }
    if (!item || item.kind !== 'published') return
    const r = el.getBoundingClientRect()
    setHover({ item, x: r.left + r.width / 2, y: r.top })
  }, [])
  const scheduleHoverClose = useCallback(() => {
    if (hoverCloseRef.current) clearTimeout(hoverCloseRef.current)
    hoverCloseRef.current = setTimeout(() => setHover(null), 220)
  }, [])
  useEffect(() => () => { if (hoverCloseRef.current) clearTimeout(hoverCloseRef.current) }, [])

  const load = useCallback(async () => {
    if (!clientId || !token) return
    setLoading(true)
    setError('')
    try {
      // Local drafts first so the grid appears immediately.
      const drafts = await loadDraftLibrary(clientId)
      setLibrary(drafts)
      // Only Meta-backed Content publishes (live=true). Old mock local marks are ignored.
      const fromDrafts = (drafts?.pieces || [])
        .map((p) => {
          const done = p.pub?.done
          if (!p.pub?.live) return null
          if (done !== 'sched' && done !== 'now') return null
          const when = parseWhen(p.pub?.time) || parseWhen(p.updatedAt)
          if (!when) return null
          return {
            id: `draft-${p.id}`,
            pieceId: p.id,
            kind: done === 'sched' ? 'scheduled' : 'published',
            title: (p.pub?.title || p.suggestion?.line || p.title || 'Video').replace(/\s+/g, ' ').trim().slice(0, 80),
            when,
            day: dayKey(when),
            permalink: p.pub?.instagramPermalink || p.pub?.facebookPermalink || '',
            source: 'content',
          }
        })
        .filter(Boolean)
      setItems(fromDrafts)
      setLoading(false)

      // Queued Meta schedules + live Instagram reels.
      const until = new Date()
      const since = new Date()
      since.setMonth(since.getMonth() - 2)
      const iso = (d) => d.toISOString().slice(0, 10)
      const [analytics, queueRes] = await Promise.all([
        api.instagramAnalytics(token, clientId, { since: iso(since), until: iso(until) }).catch(() => ({ reels: [] })),
        api.listSocialPostQueue(token, clientId).catch(() => ({ posts: [] })),
      ])
      const published = (analytics.reels || [])
        .map((r) => {
          const when = parseWhen(r.timestamp)
          if (!when) return null
          return {
            id: `ig-${r.id}`,
            kind: 'published',
            title: (r.caption || 'Published reel').replace(/\s+/g, ' ').trim().slice(0, 80),
            when,
            day: dayKey(when),
            views: r.views,
            likes: r.likes,
            comments: r.comments,
            shares: r.shares,
            thumbnail: r.thumbnail_url || '',
            permalink: r.permalink || '',
            source: 'instagram',
          }
        })
        .filter(Boolean)
      const fromQueue = (queueRes?.posts || [])
        .filter((post) => String(post.media_type || '').toUpperCase() === 'REELS' || post.video_url || post.source_type === 'content_reel')
        .map((post) => {
          const when = parseWhen(post.scheduled_at)
          if (!when) return null
          return {
            id: `queue-${post.id}`,
            postId: post.id,
            kind: 'scheduled',
            title: (post.brief?.caption || post.topic_text || 'Scheduled reel').replace(/\s+/g, ' ').trim().slice(0, 80),
            when,
            day: dayKeyFromScheduledAt(post.scheduled_at) || dayKey(when),
            scheduledAt: post.scheduled_at || '',
            source: 'queue',
          }
        })
        .filter(Boolean)
      setItems([...published, ...fromQueue, ...fromDrafts])
    } catch (err) {
      setError(err?.message || 'Could not load calendar.')
      setItems([])
      setLoading(false)
    }
  }, [clientId, token])

  useEffect(() => { load() }, [load])

  const byDay = useMemo(() => {
    const map = new Map()
    for (const it of items) {
      if (!map.has(it.day)) map.set(it.day, [])
      map.get(it.day).push(it)
    }
    for (const list of map.values()) {
      list.sort((a, b) => a.when - b.when)
    }
    return map
  }, [items])

  const cells = useMemo(() => buildMonthCells(cursor), [cursor])
  const todayKey = istTodayKey()
  const monthLabel = cursor.toLocaleString(undefined, { month: 'long', year: 'numeric' })

  async function saveScheduleTime() {
    if (!editTime) return
    setSaving(true)
    try {
      const when = inputToScheduledAt(editTime)
      if (editing?.postId) {
        await api.updateSocialPostScheduleTime(token, clientId, editing.postId, when)
      } else if (editing?.pieceId && library?.pieces?.length) {
        const nextPieces = library.pieces.map((p) => {
          if (p.id !== editing.pieceId) return p
          return {
            ...p,
            pub: { ...(p.pub || {}), time: editTime, done: 'sched' },
            updatedAt: Date.now(),
          }
        })
        const nextLib = { ...library, pieces: nextPieces, savedAt: Date.now() }
        await saveDraftLibrary(clientId, nextLib)
        setLibrary(nextLib)
      } else {
        return
      }
      setEditing(null)
      await load()
    } catch (err) {
      setError(err?.message || 'Could not update schedule.')
    } finally {
      setSaving(false)
    }
  }

  function openEdit(item) {
    if (item.kind !== 'scheduled') return
    setEditing(item)
    setEditTime(
      scheduledAtToInput(item.scheduledAt)
      || (item.when ? toIstInputValue(item.when) : ''),
    )
  }

  async function removeSchedule() {
    const ok = await confirm({
      title: 'Remove schedule?',
      message: 'This video stays as a draft and won’t publish at the scheduled time.',
      isDanger: true,
    })
    if (!ok) return
    setSaving(true)
    try {
      if (editing?.postId) {
        await api.removeSocialPostFromQueue(token, clientId, editing.postId)
      } else if (editing?.pieceId && library?.pieces?.length) {
        const nextPieces = library.pieces.map((p) => {
          if (p.id !== editing.pieceId) return p
          return {
            ...p,
            pub: { ...(p.pub || {}), done: false, time: p.pub?.time || '' },
            updatedAt: Date.now(),
          }
        })
        const nextLib = { ...library, pieces: nextPieces, savedAt: Date.now() }
        await saveDraftLibrary(clientId, nextLib)
        setLibrary(nextLib)
      } else {
        return
      }
      setEditing(null)
      await load()
    } catch (err) {
      setError(err?.message || 'Could not remove schedule.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="vc">
      <div className="mut">Videos · calendar</div>
      <div className="row" style={{ alignItems: 'flex-end', marginBottom: 14 }}>
        <h1 className="g" style={{ margin: 0 }}>{who}</h1>
        <Link className="btn" to={`/clients/${clientId}/videos/content`}>Open Content</Link>
      </div>

      <div className="vc-toolbar">
        <div className="vc-nav">
          <button type="button" className="btn" onClick={() => setCursor((c) => addMonths(c, -1))} aria-label="Previous month">‹</button>
          <h2>{monthLabel}</h2>
          <button type="button" className="btn" onClick={() => setCursor((c) => addMonths(c, 1))} aria-label="Next month">›</button>
          <button type="button" className="btn" onClick={() => setCursor(startOfMonth(new Date()))}>Today</button>
        </div>
        <div className="vc-legend mut">
          <span><i className="dot pub" /> Published</span>
          <span><i className="dot sched" /> Scheduled</span>
        </div>
      </div>

      {error ? <div className="vc-error">{error}</div> : null}
      {loading ? <div className="slot">Loading calendar…</div> : null}

      {!loading ? (
        <div className="vc-grid" role="grid" aria-label={`Calendar ${monthLabel}`}>
          {WEEKDAYS.map((d) => (
            <div key={d} className="vc-dow" role="columnheader">{d}</div>
          ))}
          {cells.map((d) => {
            const key = dayKey(d)
            const inMonth = d.getMonth() === cursor.getMonth()
            const list = byDay.get(key) || []
            return (
              <div
                key={key}
                className={`vc-cell${inMonth ? '' : ' dim'}${key === todayKey ? ' today' : ''}`}
                role="gridcell"
              >
                <div className="vc-daynum">{d.getDate()}</div>
                <div className="vc-items">
                  {list.slice(0, 4).map((it) => (
                    <button
                      key={it.id}
                      type="button"
                      className={`vc-pill ${it.kind === 'scheduled' ? 'sched' : 'pub'}`}
                      title={it.title}
                      onClick={() => openEdit(it)}
                      onMouseEnter={(e) => openHover(it, e.currentTarget)}
                      onMouseLeave={scheduleHoverClose}
                      onFocus={(e) => openHover(it, e.currentTarget)}
                      onBlur={scheduleHoverClose}
                    >
                      <em>{it.kind === 'scheduled' ? 'Scheduled' : 'Published'}</em>
                      <span>{it.title}</span>
                    </button>
                  ))}
                  {list.length > 4 ? <div className="mut vc-more">+{list.length - 4} more</div> : null}
                </div>
              </div>
            )
          })}
        </div>
      ) : null}

      {hover?.item ? (
        <div
          className="vc-tip"
          style={{ left: Math.min(hover.x, window.innerWidth - 280), top: Math.max(12, hover.y) }}
          role="dialog"
          aria-label="Published video preview"
          onMouseEnter={() => { if (hoverCloseRef.current) { clearTimeout(hoverCloseRef.current); hoverCloseRef.current = null } }}
          onMouseLeave={scheduleHoverClose}
        >
          {hover.item.thumbnail ? (
            <div className="vc-tip-thumb" style={{ backgroundImage: `url(${hover.item.thumbnail})` }} />
          ) : null}
          <b>{hover.item.title}</b>
          <div className="mut">{hover.item.when.toLocaleString()}</div>
          <div className="vc-tip-metrics">
            <span><strong>{fmtNum(hover.item.views)}</strong> views</span>
            <span><strong>{fmtNum(hover.item.likes)}</strong> likes</span>
            <span><strong>{fmtNum(hover.item.comments)}</strong> comments</span>
          </div>
          {hover.item.permalink ? (
            <a href={hover.item.permalink} target="_blank" rel="noreferrer">Open on Instagram</a>
          ) : null}
        </div>
      ) : null}

      {editing ? (
        <div className="vc-modal" role="dialog" aria-modal="true" aria-label="Reschedule video">
          <div className="vc-modal-card">
            <h3>Change schedule</h3>
            <p className="mut">{editing.title}</p>
            <label htmlFor="vc-sched-time">New time (IST)</label>
            <input
              id="vc-sched-time"
              type="datetime-local"
              value={editTime}
              onChange={(e) => setEditTime(e.target.value)}
            />
            <p className="mut" style={{ marginTop: 6 }}>{IST_SCHEDULE_HINT}</p>
            <div className="row" style={{ marginTop: 14, gap: 8, flexWrap: 'wrap' }}>
              <button type="button" className="btn" onClick={() => setEditing(null)} disabled={saving}>Cancel</button>
              <button type="button" className="btn" onClick={removeSchedule} disabled={saving}>
                {saving ? 'Removing…' : 'Remove schedule'}
              </button>
              <button type="button" className="btn pri" onClick={saveScheduleTime} disabled={saving || !editTime}>
                {saving ? 'Saving…' : 'Save time'}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}
