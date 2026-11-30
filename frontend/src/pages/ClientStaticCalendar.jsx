import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'
import api from '../api'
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
function assetUrl(path) {
  if (!path) return ''
  if (/^https?:\/\//i.test(path)) return path
  const base = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
  return `${base}${path.startsWith('/') ? '' : '/'}${path}`
}

export default function ClientStaticCalendar() {
  const { clientId } = useParams()
  const { token, user } = useAuth()
  const { confirm } = useUI()
  const who = (user?.clients || []).find((c) => c.id === clientId || c.client_id === clientId)?.name || 'Your account'

  const [cursor, setCursor] = useState(() => startOfMonth(new Date()))
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [items, setItems] = useState([])
  const [editing, setEditing] = useState(null)
  const [editTime, setEditTime] = useState('')
  const [saving, setSaving] = useState(false)
  const [hover, setHover] = useState(null)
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
      // Fast sources only — full Instagram analytics is too heavy to block the calendar.
      const [queueRes, festiveRes, mediaRes] = await Promise.all([
        api.listSocialPostQueue(token, clientId).catch(() => ({ posts: [] })),
        api.getFestivePosts(token, clientId).catch(() => ({ posts: [] })),
        api.getInstagramMedia(token, clientId, 40).catch(() => ({ media: [] })),
      ])

      const published = (mediaRes.media || [])
        .filter((m) => m && (m.media_type === 'IMAGE' || m.media_type === 'CAROUSEL_ALBUM' || !m.media_type))
        .map((p) => {
          const when = parseWhen(p.timestamp)
          if (!when) return null
          return {
            id: `ig-${p.id}`,
            kind: 'published',
            title: (p.caption || 'Published post').replace(/\s+/g, ' ').trim().slice(0, 80),
            when,
            day: dayKey(when),
            views: null,
            likes: null,
            comments: null,
            thumbnail: p.thumbnail_url || p.media_url || '',
            permalink: p.permalink || '',
          }
        })
        .filter(Boolean)

      const fromFestivePublished = (festiveRes.posts || [])
        .filter((p) => p.publish_status === 'published')
        .map((p) => {
          const when = parseWhen(p.created_at)
          if (!when) return null
          return {
            id: `pub-${p.id}`,
            kind: 'published',
            title: (p.brief?.headline || p.topic_text || 'Published').replace(/\s+/g, ' ').trim().slice(0, 80),
            when,
            day: dayKey(when),
            views: null,
            likes: null,
            comments: null,
            thumbnail: assetUrl(p.image_url),
            permalink: p.instagram_permalink || '',
          }
        })
        .filter(Boolean)

      const scheduled = (queueRes.posts || [])
        .map((p, idx) => {
          const when = parseWhen(p.scheduled_at)
            || (() => {
              const d = new Date()
              d.setHours(9, 0, 0, 0)
              d.setDate(d.getDate() + idx + 1)
              return d
            })()
          const day = dayKeyFromScheduledAt(p.scheduled_at) || dayKey(when)
          return {
            id: `sched-${p.id}`,
            postId: p.id,
            kind: 'scheduled',
            title: (p.brief?.headline || p.topic_text || p.brief?.caption || 'Scheduled post').replace(/\s+/g, ' ').trim().slice(0, 80),
            when,
            day,
            scheduledAt: p.scheduled_at || '',
            thumbnail: assetUrl(p.image_url),
            hasExactTime: !!p.scheduled_at,
          }
        })

      setItems([...published, ...fromFestivePublished, ...scheduled])
    } catch (err) {
      setError(err?.message || 'Could not load calendar.')
      setItems([])
    } finally {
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
    for (const list of map.values()) list.sort((a, b) => a.when - b.when)
    return map
  }, [items])

  const cells = useMemo(() => buildMonthCells(cursor), [cursor])
  const todayKey = istTodayKey()
  const monthLabel = cursor.toLocaleString(undefined, { month: 'long', year: 'numeric' })

  async function saveScheduleTime() {
    if (!editing?.postId || !editTime) return
    setSaving(true)
    try {
      await api.updateSocialPostScheduleTime(
        token,
        clientId,
        editing.postId,
        inputToScheduledAt(editTime),
      )
      setEditing(null)
      await load()
    } catch (err) {
      setError(err?.message || 'Could not update schedule.')
    } finally {
      setSaving(false)
    }
  }

  async function removeSchedule() {
    if (!editing?.postId) return
    const ok = await confirm({
      title: 'Remove schedule?',
      message: 'This post stays as a draft and won’t publish at the scheduled time.',
      isDanger: true,
    })
    if (!ok) return
    setSaving(true)
    try {
      await api.removeSocialPostFromQueue(token, clientId, editing.postId)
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
      <div className="mut">Static posts · calendar</div>
      <div className="row" style={{ alignItems: 'flex-end', marginBottom: 14 }}>
        <h1 className="g" style={{ margin: 0 }}>{who}</h1>
        <Link className="btn" to={`/clients/${clientId}/social/generate`}>Create post</Link>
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
          {WEEKDAYS.map((d) => <div key={d} className="vc-dow" role="columnheader">{d}</div>)}
          {cells.map((d) => {
            const key = dayKey(d)
            const inMonth = d.getMonth() === cursor.getMonth()
            const list = byDay.get(key) || []
            return (
              <div key={key} className={`vc-cell${inMonth ? '' : ' dim'}${key === todayKey ? ' today' : ''}`} role="gridcell">
                <div className="vc-daynum">{d.getDate()}</div>
                <div className="vc-items">
                  {list.slice(0, 4).map((it) => (
                    <button
                      key={it.id}
                      type="button"
                      className={`vc-pill ${it.kind === 'scheduled' ? 'sched' : 'pub'}`}
                      title={it.title}
                      onClick={() => {
                        if (it.kind !== 'scheduled') return
                        setEditing(it)
                        setEditTime(
                          scheduledAtToInput(it.scheduledAt)
                          || (it.when ? toIstInputValue(it.when) : ''),
                        )
                      }}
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
          aria-label="Published post preview"
          onMouseEnter={() => { if (hoverCloseRef.current) { clearTimeout(hoverCloseRef.current); hoverCloseRef.current = null } }}
          onMouseLeave={scheduleHoverClose}
        >
          {hover.item.thumbnail ? <div className="vc-tip-thumb" style={{ backgroundImage: `url(${hover.item.thumbnail})` }} /> : null}
          <b>{hover.item.title}</b>
          <div className="mut">{hover.item.when.toLocaleString()}</div>
          {(hover.item.views != null || hover.item.likes != null) ? (
            <div className="vc-tip-metrics">
              <span><strong>{fmtNum(hover.item.views)}</strong> views</span>
              <span><strong>{fmtNum(hover.item.likes)}</strong> likes</span>
              <span><strong>{fmtNum(hover.item.comments)}</strong> comments</span>
            </div>
          ) : (
            <div className="mut" style={{ marginTop: 6 }}>Published static post</div>
          )}
          {hover.item.permalink ? <a href={hover.item.permalink} target="_blank" rel="noreferrer">Open on Instagram</a> : null}
        </div>
      ) : null}

      {editing ? (
        <div className="vc-modal" role="dialog" aria-modal="true" aria-label="Reschedule post">
          <div className="vc-modal-card">
            <h3>Change schedule</h3>
            <p className="mut">{editing.title}</p>
            <label htmlFor="sc-sched-time">New time (IST)</label>
            <input id="sc-sched-time" type="datetime-local" value={editTime} onChange={(e) => setEditTime(e.target.value)} />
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
