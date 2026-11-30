import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  BarElement,
  Tooltip,
  Legend,
} from 'chart.js'
import { Bar, Line } from 'react-chartjs-2'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, BarElement, Tooltip, Legend)

const CARD = {
  background: '#fff',
  border: '1px solid #f1f5f9',
  borderRadius: 16,
  padding: 20,
  width: '100%',
  boxSizing: 'border-box',
  boxShadow: '0 4px 6px -1px rgba(0,0,0,0.02), 0 2px 4px -2px rgba(0,0,0,0.02)',
}

const TABS = [
  { id: 'performance', label: 'Performance' },
  { id: 'content', label: 'Content' },
  { id: 'insights', label: 'AI Insights' },
]

const CHART_METRICS = [
  { id: 'reach', label: 'Reach', color: '#ff4d00', key: 'reach' },
  { id: 'views', label: 'Views', color: '#7c5cbf', key: 'views' },
  { id: 'likes', label: 'Likes', color: '#c24141', key: 'likes' },
  { id: 'comments', label: 'Comments', color: '#16845b', key: 'comments' },
  { id: 'saves', label: 'Saves', color: '#0ea5e9', key: 'saves' },
  { id: 'shares', label: 'Shares', color: '#a21caf', key: 'shares' },
  { id: 'profile_views', label: 'Profile', color: '#059669', key: 'profile_views' },
  { id: 'followers', label: 'Follows', color: '#db2777', key: 'follower_count' },
]

const FUNNEL_STD = {
  engaged: 5,
  profile: 1.7,
  follow: 0.23,
}

function fmtNum(value) {
  if (value == null || Number.isNaN(Number(value))) return '—'
  return Number(value).toLocaleString()
}

function fmtPct(value) {
  if (value == null || Number.isNaN(Number(value))) return '—'
  return `${Number(value).toFixed(1)}%`
}

function fmtWatch(seconds) {
  if (seconds == null || Number.isNaN(Number(seconds))) return '—'
  const n = Number(seconds)
  if (n >= 60) {
    const m = Math.floor(n / 60)
    const s = Math.round(n % 60)
    return `${m}m ${s}s`
  }
  return `${n % 1 === 0 ? n : n.toFixed(1)}s`
}

function captionLabel(reel) {
  const text = (reel?.caption || '').replace(/\s+/g, ' ').trim()
  if (text) return text.length > 42 ? `${text.slice(0, 42)}…` : text
  const d = reel?.timestamp ? new Date(reel.timestamp) : null
  return d && !Number.isNaN(d.getTime())
    ? d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
    : 'Reel'
}

function skipColor(rate) {
  if (rate == null) return '#64748b'
  if (rate >= 50) return '#ef4444'
  if (rate >= 35) return '#d97706'
  return '#10b981'
}

function RateRow({ label, value, warn }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, padding: '6px 0' }}>
      <span style={{ color: '#64748b' }}>{label}</span>
      <span style={{ fontWeight: 600, color: warn ? skipColor(value) : '#0f172a' }}>{fmtPct(value)}</span>
    </div>
  )
}

function oneLine(text, max = 88) {
  const t = String(text || '').replace(/\s+/g, ' ').trim()
  if (!t) return '—'
  return t.length > max ? `${t.slice(0, max)}…` : t
}

function toSeries(tsRows) {
  return (tsRows || []).map((r) => ({
    end_time: r?.end_time,
    value: Number(r?.value) || 0,
  }))
}

function dayEndsBetween(sinceDate, untilDate) {
  const start = new Date(`${sinceDate}T00:00:00Z`)
  const end = new Date(`${untilDate}T00:00:00Z`)
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return []
  const lo = start <= end ? start : end
  const hi = start <= end ? end : start
  const out = []
  const cur = new Date(lo)
  while (cur <= hi) {
    const endTime = new Date(cur)
    endTime.setUTCDate(endTime.getUTCDate() + 1)
    out.push(endTime.toISOString())
    cur.setUTCDate(cur.getUTCDate() + 1)
  }
  return out
}

function synthesizeSeries(total, dayEnds) {
  const n = Number(total) || 0
  if (!dayEnds.length || n <= 0) return []
  return dayEnds.map((end_time, i) => ({
    end_time,
    value: i === dayEnds.length - 1 ? n : 0,
  }))
}

function deltaHalf(values) {
  if (!values?.length || values.length < 4) return null
  const mid = Math.floor(values.length / 2)
  const first = values.slice(0, mid).reduce((a, b) => a + b, 0)
  const second = values.slice(mid).reduce((a, b) => a + b, 0)
  if (first <= 0) return second > 0 ? 100 : 0
  return Math.round(((second - first) / first) * 100)
}

function clamp(n, lo, hi) {
  return Math.max(lo, Math.min(hi, n))
}

function FunnelCone({ reach, engaged, profile, follow }) {
  const safeReach = Math.max(Number(reach) || 0, 0)
  const raw = [
    { id: 'reach', label: 'Reached', value: safeReach },
    { id: 'engaged', label: 'Engaged', value: Math.max(Number(engaged) || 0, 0) },
    { id: 'profile', label: 'Profile Views', value: Math.max(Number(profile) || 0, 0) },
    { id: 'follow', label: 'Followed', value: Math.max(Number(follow) || 0, 0) },
  ]
  const idealWidths = { reach: 88, engaged: 52, profile: 26, follow: 11 }
  const steps = raw.map((step) => {
    const actualPct = safeReach > 0 ? (step.value / safeReach) * 100 : 0
    const standardPct = step.id === 'reach' ? 100 : FUNNEL_STD[step.id]
    const ratio = standardPct > 0 ? actualPct / standardPct : 1
    const width = step.id === 'reach' ? idealWidths.reach : idealWidths[step.id] * clamp(ratio, 0.12, 1.0)
    return { ...step, actualPct, standardPct, width, idealWidth: idealWidths[step.id] }
  })

  let worst = null
  for (let i = 1; i < steps.length; i += 1) {
    const prev = Math.max(1, steps[i - 1].value)
    const conv = (steps[i].value / prev) * 100
    if (!worst || conv < worst.conv) worst = { from: steps[i - 1].label, to: steps[i].label, conv }
  }

  const vbW = 460
  const vbH = 260
  const stageH = vbH / steps.length
  const cx = vbW / 2

  const pointsForBand = (i) => {
    const step = steps[i]
    const next = steps[i + 1]
    const topW = (step.width / 100) * vbW
    const botW = next ? (next.width / 100) * vbW : Math.max(topW * 0.55, 28)
    const y0 = i * stageH
    const y1 = (i + 1) * stageH
    return [
      [cx - topW / 2, y0],
      [cx + topW / 2, y0],
      [cx + botW / 2, y1],
      [cx - botW / 2, y1],
    ]
  }

  const ghostPath = (() => {
    const ghostPts = []
    for (let i = 0; i < steps.length; i += 1) {
      const step = steps[i]
      const next = steps[i + 1]
      const y0 = i * stageH
      const y1 = (i + 1) * stageH
      const topHalf = ((step.idealWidth / 100) * vbW) / 2
      const botHalf = ((next ? next.idealWidth : step.idealWidth * 0.55) / 100 * vbW) / 2
      if (i === 0) {
        ghostPts.push({ lx: cx - topHalf, rx: cx + topHalf, y: y0 })
      }
      ghostPts.push({ lx: cx - botHalf, rx: cx + botHalf, y: y1 })
    }
    return [
      `M ${ghostPts[0].lx.toFixed(1)} ${ghostPts[0].y.toFixed(1)}`,
      ...ghostPts.slice(1).map((p) => `L ${p.lx.toFixed(1)} ${p.y.toFixed(1)}`),
      ...[...ghostPts].reverse().map((p) => `L ${p.rx.toFixed(1)} ${p.y.toFixed(1)}`),
      'Z',
    ].join(' ')
  })()

  const colors = ['#ff7a3d', '#ff4d00', '#e04400', '#c2410c']

  const polys = steps.map((s, i) => {
    const pts = pointsForBand(i)
    const topW = Math.abs(pts[1][0] - pts[0][0])
    const botW = Math.abs(pts[2][0] - pts[3][0])
    const midW = Math.min(topW, botW)
    const outside = midW < 120
    return {
      ...s,
      i,
      pts,
      outside,
      topW,
      botW,
      midW,
      showRate: s.id !== 'reach' && (outside || midW > 90),
      rateText: s.id === 'reach' ? null : `${s.actualPct.toFixed(1)}% · std ${s.standardPct}%`,
    }
  })

  return (
    <div style={{ maxWidth: 560, margin: '0 auto' }}>
      <svg viewBox={`0 0 ${vbW} ${vbH}`} style={{ width: '100%', height: 'auto', display: 'block' }} role="img" aria-label="Conversion funnel">
        <path d={ghostPath} fill="none" stroke="#94a3b8" strokeWidth="1.2" strokeDasharray="5 4" opacity="0.75" />
        {polys.map((p, i) => {
          return <polygon key={p.id} points={p.pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')} fill={colors[i]} opacity={worst && worst.to === p.label ? 0.9 : 0.95} />
        })}
        {polys.map((p) => {
          const y = p.i * stageH + stageH / 2
          const label = `${p.label} · ${fmtNum(p.value)}`
          const rightEdge = cx + Math.max(p.topW, p.botW) / 2 + 14
          const lineX = cx + Math.min(p.topW, p.botW) / 2 + 2
          if (p.outside) {
            return (
              <g key={`${p.id}-out`}>
                <line x1={lineX} y1={y} x2={rightEdge} y2={y} stroke="#cbd5e1" strokeWidth="1" />
                <text x={rightEdge + 4} y={p.showRate ? y - 6 : y} textAnchor="start" dominantBaseline="middle" fill="#0f172a" fontSize="11" fontWeight="700">
                  {label}
                </text>
                {p.showRate ? (
                  <text x={rightEdge + 4} y={y + 10} textAnchor="start" dominantBaseline="middle" fill="#64748b" fontSize="9">
                    {p.rateText}
                  </text>
                ) : null}
              </g>
            )
          }
          return (
            <g key={`${p.id}-in`}>
              <text
                x={cx}
                y={p.showRate ? y - 6 : y}
                textAnchor="middle"
                dominantBaseline="middle"
                fill="#fff"
                fontSize="11"
                fontWeight="700"
              >
                {label}
              </text>
              {p.showRate ? (
                <text x={cx} y={y + 10} textAnchor="middle" dominantBaseline="middle" fill="rgba(255,255,255,0.86)" fontSize="9">
                  {p.rateText}
                </text>
              ) : null}
            </g>
          )
        })}
      </svg>
      {worst ? (
        <div style={{ marginTop: 8, fontSize: 13, color: '#9a3412', background: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 10, padding: '10px 12px' }}>
          Biggest leak: {worst.from} → {worst.to}. {worst.conv.toFixed(1)}% of previous step converted.
        </div>
      ) : null}
    </div>
  )
}

function StatCard({ title, value, lines }) {
  return (
    <div style={{ ...CARD, minHeight: 138, padding: 16 }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: '#64748b', letterSpacing: '0.05em', textTransform: 'uppercase' }}>{title}</div>
      <div style={{ fontSize: 30, fontWeight: 800, color: '#0f172a', marginTop: 8 }}>{value}</div>
      <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 4 }}>
        {(lines || []).map((line) => (
          <div key={line} style={{ fontSize: 12, color: '#64748b' }}>{line}</div>
        ))}
      </div>
    </div>
  )
}

export default function InstagramAnalyticsDashboard({
  fetchAnalytics,
  fetchInsights,
  onDisconnect,
  disconnecting = false,
  onLoaded,
  showDisconnect = true,
  embedded = false,
}) {
  const [tab, setTab] = useState('performance')
  const [metrics, setMetrics] = useState(null)
  const [timeSeries, setTimeSeries] = useState(null)
  const [viewsByFollowType, setViewsByFollowType] = useState(null)
  const [interactionsByContentType, setInteractionsByContentType] = useState(null)
  const [reels, setReels] = useState([])
  const [reelSummary, setReelSummary] = useState(null)
  const [openReelId, setOpenReelId] = useState(null)
  const [loadingAnalytics, setLoadingAnalytics] = useState(false)
  const [showDatePicker, setShowDatePicker] = useState(false)
  const [activeSeries, setActiveSeries] = useState({
    reach: true,
    views: true,
    likes: false,
    comments: false,
    saves: false,
    shares: false,
    profile_views: false,
    followers: false,
  })
  const [sortKey, setSortKey] = useState('views')
  const [sortDir, setSortDir] = useState('desc')
  const [tokenExpired, setTokenExpired] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [insights, setInsights] = useState(null)
  const [insightsLoading, setInsightsLoading] = useState(false)
  const [insightsError, setInsightsError] = useState('')

  const fmtDate = (d) => d.toISOString().slice(0, 10)
  const today = new Date()
  const [sinceDate, setSinceDate] = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 7); return fmtDate(d)
  })
  const [untilDate, setUntilDate] = useState(() => fmtDate(today))
  const [activePreset, setActivePreset] = useState(7)

  function setPreset(preset) {
    let end = new Date()
    let start = new Date()
    if (typeof preset === 'number') {
      start.setDate(start.getDate() - preset)
    } else if (preset === 'this_month') {
      start = new Date(end.getFullYear(), end.getMonth(), 1)
    } else if (preset === 'last_month') {
      start = new Date(end.getFullYear(), end.getMonth() - 1, 1)
      end = new Date(end.getFullYear(), end.getMonth(), 0)
    }
    setSinceDate(fmtDate(start))
    setUntilDate(fmtDate(end))
    setActivePreset(preset)
  }

  const fetchRef = useRef(fetchAnalytics)
  fetchRef.current = fetchAnalytics
  const insightsRef = useRef(fetchInsights)
  insightsRef.current = fetchInsights

  async function generateInsights() {
    if (!insightsRef.current) return
    setInsightsLoading(true)
    setInsightsError('')
    try {
      const data = await insightsRef.current({ since: sinceDate, until: untilDate })
      setInsights(data?.insights || data)
    } catch (err) {
      setInsightsError(err?.message || 'Could not generate insights')
    } finally {
      setInsightsLoading(false)
    }
  }

  useEffect(() => {
    let cancelled = false
    setLoadingAnalytics(true)
    setLoadError('')
    setInsights(null)
    setInsightsError('')
    ;(async () => {
      try {
        const data = await fetchRef.current({ since: sinceDate, until: untilDate })
        if (cancelled) return
        setTokenExpired(Boolean(data?.token_expired))
        setMetrics(data.metrics || null)
        setTimeSeries(data.time_series || null)
        setViewsByFollowType(data.views_by_follow_type || null)
        setInteractionsByContentType(data.interactions_by_content_type || null)
        setReels(Array.isArray(data.reels) ? data.reels : [])
        setReelSummary(data.reel_summary || null)
        setOpenReelId((data.reels || [])[0]?.id || null)
        if (onLoaded) onLoaded(data)
        if (insightsRef.current) {
          // Auto-populate insights so the user does not have to click Generate every time.
          generateInsights()
        }
      } catch (err) {
        if (!cancelled) setLoadError(err?.message || 'Could not load Instagram analytics')
      } finally {
        if (!cancelled) setLoadingAnalytics(false)
      }
    })()
    return () => { cancelled = true }
  }, [sinceDate, untilDate])

  const baseSeries = useMemo(() => {
    const ts = timeSeries || {}
    const dayEnds = dayEndsBetween(sinceDate, untilDate)
    const fallbackTotals = {
      reach: Number(metrics?.reach) || 0,
      views: Number(metrics?.views) || 0,
      likes: Number(metrics?.likes) || 0,
      comments: Number(metrics?.comments) || 0,
      saves: Number(metrics?.saves) || 0,
      shares: Number(metrics?.shares) || 0,
      profile_views: Number(metrics?.profile_views) || 0,
      followers: Math.max(0, Number(metrics?.follows_and_unfollows) || 0),
    }

    let reachRows = toSeries(ts.reach)
    if (!reachRows.length && fallbackTotals.reach > 0) {
      reachRows = synthesizeSeries(fallbackTotals.reach, dayEnds)
    }

    const labelsRows = reachRows.length
      ? reachRows
      : (toSeries(ts.views).length
        ? toSeries(ts.views)
        : (toSeries(ts.follower_count).length
          ? toSeries(ts.follower_count)
          : synthesizeSeries(
            Math.max(...Object.values(fallbackTotals), 0),
            dayEnds,
          )))
    const labels = labelsRows.map((v) => {
      if (!v.end_time) return ''
      const d = new Date(v.end_time)
      return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
    })

    const out = {}
    CHART_METRICS.forEach((m) => {
      let rows = toSeries(ts[m.key])
      if (!rows.length && fallbackTotals[m.id] > 0) {
        rows = synthesizeSeries(fallbackTotals[m.id], dayEnds.length ? dayEnds : labelsRows.map((r) => r.end_time))
      }
      out[m.id] = rows.map((r) => r.value)
    })

    // Meta often skips day-level views. Build a transparent estimate from reach trend.
    if ((!out.views || !out.views.some((v) => v > 0)) && reachRows.length && Number(metrics?.views) > 0 && Number(metrics?.reach) > 0) {
      const ratio = Number(metrics.views) / Number(metrics.reach)
      out.views = reachRows.map((r) => Math.max(0, Math.round(r.value * ratio)))
    }

    // Meta can omit some day-level series even when totals exist. Build estimate lines.
    const estimateFromTotal = (key, total) => {
      if ((out[key] || []).some((v) => v > 0) || !reachRows.length || !(Number(total) > 0) || !(Number(metrics?.reach) > 0)) return
      const ratio = Number(total) / Number(metrics.reach)
      out[key] = reachRows.map((r) => Math.max(0, Math.round(r.value * ratio)))
    }
    estimateFromTotal('likes', metrics?.likes)
    estimateFromTotal('comments', metrics?.comments)
    estimateFromTotal('saves', metrics?.saves)
    estimateFromTotal('shares', metrics?.shares)
    estimateFromTotal('profile_views', metrics?.profile_views)

    return { labels, series: out, fallbackTotals }
  }, [timeSeries, metrics, sinceDate, untilDate])

  const metricMeta = useMemo(() => {
    const out = {}
    CHART_METRICS.forEach((m) => {
      const values = baseSeries.series[m.id] || []
      const seriesTotal = values.reduce((a, b) => a + b, 0)
      const fallback = baseSeries.fallbackTotals?.[m.id] || 0
      const total = seriesTotal > 0 ? seriesTotal : fallback
      out[m.id] = {
        values,
        total,
        delta: deltaHalf(values),
        available: values.length > 0 || total > 0,
      }
    })
    return out
  }, [baseSeries])

  const chartData = useMemo(() => {
    const datasets = CHART_METRICS.filter((m) => activeSeries[m.id] && metricMeta[m.id]?.available).map((m) => ({
      label: m.id === 'views' && !(timeSeries?.views || []).length ? 'Views (estimated)' : m.label,
      data: metricMeta[m.id].values,
      borderColor: m.color,
      backgroundColor: `${m.color}1f`,
      borderWidth: 2.4,
      pointRadius: baseSeries.labels.length > 40 ? 0 : 3,
      pointHoverRadius: 5,
      tension: 0.35,
    }))

    return {
      labels: baseSeries.labels.length ? baseSeries.labels : ['No data'],
      datasets: datasets.length
        ? datasets
        : [{ label: 'No series', data: [0], borderColor: '#cbd5e1', backgroundColor: 'transparent' }],
    }
  }, [activeSeries, metricMeta, baseSeries, timeSeries])

  const chartOptions = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: '#1e293b',
        padding: 12,
        titleFont: { size: 13, family: 'Helvetica Neue' },
        bodyFont: { size: 13, family: 'Helvetica Neue' },
        displayColors: true,
        cornerRadius: 8,
      },
    },
    scales: {
      x: {
        grid: { display: false },
        ticks: { color: '#64748b', maxTicksLimit: baseSeries.labels.length > 40 ? 10 : 14 },
        border: { display: false },
      },
      y: {
        grid: { color: '#f1f5f9' },
        ticks: { color: '#94a3b8' },
        border: { display: false },
      },
    },
    interaction: { intersect: false, mode: 'index' },
  }), [baseSeries.labels.length])

  const netFollowers = useMemo(() => {
    const fromSeries = (baseSeries.series.followers || []).reduce((a, b) => a + b, 0)
    if (fromSeries !== 0) return fromSeries
    return Number(metrics?.follows_and_unfollows) || 0
  }, [baseSeries, metrics])

  const funnel = useMemo(() => ({
    reach: Number(metrics?.reach) || 0,
    engaged: Number(metrics?.accounts_engaged) || 0,
    profile: Number(metrics?.profile_views) || 0,
    follow: Math.max(0, netFollowers),
  }), [metrics, netFollowers])

  const sortedReels = useMemo(() => {
    const rows = [...(reels || [])]
    const dir = sortDir === 'asc' ? 1 : -1
    rows.sort((a, b) => {
      const av = Number(a?.[sortKey]) || 0
      const bv = Number(b?.[sortKey]) || 0
      if (av === bv) return 0
      return av > bv ? dir : -dir
    })
    return rows
  }, [reels, sortKey, sortDir])

  const reelBarData = useMemo(() => {
    const top = sortedReels.slice(0, 8)
    if (!top.length) return null
    return {
      labels: top.map(captionLabel),
      datasets: [{
        label: 'Views',
        data: top.map((r) => Number(r.views) || 0),
        backgroundColor: 'rgba(255,77,0,0.75)',
        borderRadius: 6,
      }],
    }
  }, [sortedReels])

  const barOptions = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: { backgroundColor: '#1e293b', padding: 12, displayColors: false, cornerRadius: 8 },
    },
    scales: {
      x: { grid: { display: false }, ticks: { color: '#64748b', font: { size: 11 }, maxRotation: 40 } },
      y: { grid: { color: '#f1f5f9' }, ticks: { color: '#94a3b8' }, border: { display: false } },
    },
  }

  function toggleSeries(id) {
    setActiveSeries((prev) => {
      const on = Object.values(prev).filter(Boolean).length
      if (prev[id] && on <= 1) return prev
      return { ...prev, [id]: !prev[id] }
    })
  }

  function toggleSort(key) {
    if (sortKey === key) setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))
    else {
      setSortKey(key)
      setSortDir('desc')
    }
  }

  const activeObj = [
    { id: 7, label: 'Last 7 Days' },
    { id: 14, label: 'Last 14 Days' },
    { id: 30, label: 'Last 30 Days' },
    { id: 90, label: 'Last 90 Days' },
    { id: 'this_month', label: 'This Month' },
    { id: 'last_month', label: 'Last Month' },
  ].find((p) => p.id === activePreset)

  const followerViews = Number(viewsByFollowType?.follower) || 0
  const nonFollowerViews = Number(viewsByFollowType?.non_follower) || 0
  const reelShareViews = Number(metrics?.views) > 0
    ? ((Number((timeSeries?.views || []).reduce((a, b) => a + (Number(b.value) || 0), 0)) || Number(metrics?.views)) / Number(metrics.views)) * 100
    : null

  return (
    <div className="plug-page animate-fade-in" style={{ padding: embedded ? '0 0 36px' : '0 24px 48px', maxWidth: 1200, width: '100%', margin: '0 auto', fontFamily: 'Helvetica Neue, Helvetica, Arial, sans-serif', boxSizing: 'border-box' }}>
      {!embedded && (
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20, paddingTop: 24 }}>
        <div>
          <p className="plug-kicker">Analytics</p>
          <h1 className="plug-title">Instagram</h1>
          <p className="plug-subtitle">Overview of your Instagram performance</p>
        </div>
        {showDisconnect && onDisconnect ? (
          <button type="button" className="btn btn-secondary" onClick={onDisconnect} disabled={disconnecting}>
            <i className="fa-brands fa-instagram" style={{ marginRight: 8, color: '#e1306c' }} />Disconnect
          </button>
        ) : <span />}
      </div>
      )}

      {tokenExpired && <div style={{ marginBottom: 12, padding: 12, background: '#fff7ed', border: '1px solid #fdba74', borderRadius: 8, color: '#9a3412', fontSize: 14 }}>Instagram token expired. Reconnect it from Connections.</div>}
      {loadError && <div style={{ marginBottom: 12, padding: 12, background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 8, color: '#991b1b', fontSize: 14 }}>{loadError}</div>}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16, gap: 12, flexWrap: 'wrap' }}>
        <div style={{ position: 'relative' }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: '#94a3b8', letterSpacing: '0.05em', marginBottom: 6, textTransform: 'uppercase' }}>Range Filter</div>
          <button
            onClick={() => setShowDatePicker((v) => !v)}
            disabled={loadingAnalytics}
            style={{ display: 'flex', alignItems: 'center', gap: 8, background: '#fff', border: '1px solid #cbd5e1', padding: '8px 16px', borderRadius: 8, cursor: 'pointer', color: '#334155', fontWeight: 500, fontSize: 14 }}
          >
            <i className="fa-regular fa-calendar" style={{ color: '#ff4d00' }} />
            {activeObj?.label || 'Custom Range'}
          </button>
          {showDatePicker && (
            <div style={{ position: 'absolute', top: '100%', left: 0, marginTop: 8, background: '#fff', border: '1px solid #e2e8f0', borderRadius: 12, padding: 8, boxShadow: '0 10px 25px -5px rgba(0,0,0,0.1)', zIndex: 50, width: 260 }}>
              {[7, 14, 30, 90, 'this_month', 'last_month'].map((id) => (
                <button
                  key={String(id)}
                  onClick={() => { setPreset(id); setShowDatePicker(false) }}
                  style={{ width: '100%', padding: '10px 16px', background: activePreset === id ? '#f8fafc' : 'transparent', border: 'none', borderRadius: 8, textAlign: 'left', cursor: 'pointer', fontSize: 13, color: activePreset === id ? '#ff4d00' : '#475569', fontWeight: activePreset === id ? 600 : 500 }}
                >
                  {id === 7 ? 'Last 7 Days' : id === 14 ? 'Last 14 Days' : id === 30 ? 'Last 30 Days' : id === 90 ? 'Last 90 Days' : id === 'this_month' ? 'This Month' : 'Last Month'}
                </button>
              ))}
            </div>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, background: '#fff', padding: '8px 16px', borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 13, color: '#64748b' }}>
          <i className="fa-solid fa-clock-rotate-left" style={{ color: '#94a3b8' }} />
          {sinceDate} to {untilDate}
        </div>
      </div>

      <div role="tablist" aria-label="Analytics sections" style={{ display: 'flex', gap: 4, width: '100%', marginBottom: 20, padding: 4, background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 12, boxSizing: 'border-box' }}>
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            style={{ flex: 1, border: 'none', borderRadius: 8, padding: '10px 14px', cursor: 'pointer', background: tab === t.id ? '#fff' : 'transparent', boxShadow: tab === t.id ? '0 1px 3px rgba(0,0,0,0.08)' : 'none', color: tab === t.id ? '#0f172a' : '#64748b', fontWeight: tab === t.id ? 700 : 500, fontSize: 13 }}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loadingAnalytics && <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 12, background: '#ffe8de', color: '#9a3412', border: '1px solid #ff4d00', marginBottom: 16 }}><i className="fa-solid fa-circle-notch fa-spin" style={{ marginRight: 8 }} />Refreshing data...</div>}

      <div style={{ minHeight: 760, width: '100%' }}>
        {tab === 'performance' && (
          <div style={{ width: '100%' }}>
            <div style={{ ...CARD, marginBottom: 16 }}>
              <div style={{ marginBottom: 14 }}>
                <h3 style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 700, color: '#0f172a' }}>Performance over time</h3>
                <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>
                  Date-range account totals. When Meta omits day-level rows, totals are plotted on the last day of the range (views may be estimated from reach).
                </p>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 16 }}>
                {CHART_METRICS.map((m) => {
                  const meta = metricMeta[m.id]
                  const disabled = !meta?.available
                  const on = activeSeries[m.id]
                  return (
                    <button
                      key={m.id}
                      type="button"
                      disabled={disabled}
                      onClick={() => toggleSeries(m.id)}
                      style={{ border: `1px solid ${on ? m.color : '#e2e8f0'}`, background: on ? `${m.color}10` : '#fff', opacity: disabled ? 0.45 : 1, borderRadius: 10, padding: '10px 12px', minWidth: 108, cursor: disabled ? 'not-allowed' : 'pointer', textAlign: 'left' }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#64748b', marginBottom: 3 }}>
                        <span style={{ width: 8, height: 8, borderRadius: 999, background: m.color, display: 'inline-block' }} />
                        {m.label}
                      </div>
                      <div style={{ fontSize: 16, fontWeight: 800, color: '#0f172a' }}>{fmtNum(meta?.total)}</div>
                      <div style={{ fontSize: 11, color: '#94a3b8' }}>{meta?.delta == null ? 'No previous' : `${meta.delta > 0 ? '↗' : meta.delta < 0 ? '↘' : '→'} ${Math.abs(meta.delta)}%`}</div>
                    </button>
                  )
                })}
              </div>
              <div style={{ height: 340 }}>
                <Line data={chartData} options={chartOptions} />
              </div>
            </div>

            <div style={{ ...CARD, marginBottom: 16 }}>
              <h3 style={{ margin: '0 0 10px', fontSize: 16, fontWeight: 700, color: '#0f172a' }}>Conversion funnel</h3>
              <p style={{ margin: '0 0 14px', fontSize: 13, color: '#64748b' }}>Reach → engaged → profile views → net follows in this range.</p>
              <div style={{ display: 'grid', gridTemplateColumns: '60% 40%', gap: 14, alignItems: 'stretch' }}>
                <div style={{ background: '#fff', border: '1px solid #f1f5f9', borderRadius: 12, padding: 8 }}>
                  <FunnelCone reach={funnel.reach} engaged={funnel.engaged} profile={funnel.profile} follow={funnel.follow} />
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 10, minWidth: 0, width: '100%' }}>
                  {[
                    { key: 'Summary', text: insights?.summary || '' },
                    { key: 'Working', text: insights?.whats_working?.[0] || '' },
                    { key: 'Missing', text: insights?.whats_leaking?.[0] || '' },
                    { key: 'Opportunity', text: insights?.opportunities?.[0] || insights?.next_steps?.[0] || '' },
                  ].map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => setTab('insights')}
                      style={{
                        textAlign: 'left',
                        border: '1px solid #e2e8f0',
                        background: '#fff',
                        borderRadius: 10,
                        padding: '10px 12px',
                        cursor: 'pointer',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 10,
                        minWidth: 0,
                        width: '100%',
                        overflow: 'hidden',
                      }}
                    >
                      <div style={{ minWidth: 0, width: '100%', overflow: 'hidden' }}>
                        <div style={{ fontSize: 11, fontWeight: 800, color: '#64748b', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{item.key}</div>
                        <div style={{ fontSize: 13, color: '#0f172a', fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {item.text
                            ? oneLine(item.text)
                            : (
                              <>
                                <i className="fa-solid fa-circle-notch fa-spin" style={{ marginRight: 8, color: '#94a3b8' }} />
                                Generating insight...
                              </>
                            )}
                        </div>
                      </div>
                      <i className="fa-solid fa-arrow-right" style={{ color: '#ff4d00', flexShrink: 0 }} />
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div style={{ display: 'grid', width: '100%', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 14 }}>
              <StatCard
                title="Views"
                value={fmtNum(metrics?.views)}
                lines={[
                  `Followers: ${fmtNum(followerViews)}`,
                  `Non-followers: ${fmtNum(nonFollowerViews)}`,
                  reelShareViews == null ? 'Video share: —' : `Video share trend: ${reelShareViews.toFixed(1)}%`,
                ]}
              />
              <StatCard
                title="Accounts Reached"
                value={fmtNum(metrics?.reach)}
                lines={[
                  `Accounts Engaged: ${fmtNum(metrics?.accounts_engaged)}`,
                  `Profile Views: ${fmtNum(metrics?.profile_views)}`,
                  'Focus: reels and video formats',
                ]}
              />
              <StatCard
                title="Total Interactions"
                value={fmtNum(metrics?.total_interactions)}
                lines={[
                  `Likes ${fmtNum(metrics?.likes)} · Comments ${fmtNum(metrics?.comments)}`,
                  `Shares ${fmtNum(metrics?.shares)} · Saves ${fmtNum(metrics?.saves)}`,
                  `Reel interactions: ${fmtNum(interactionsByContentType?.reels || 0)}`,
                ]}
              />
              <StatCard
                title="Net Follows"
                value={fmtNum(netFollowers)}
                lines={[
                  'From follower day-series fallback',
                  `Follows & unfollows: ${fmtNum(metrics?.follows_and_unfollows)}`,
                  'Used in funnel conversion',
                ]}
              />
            </div>
          </div>
        )}

        {tab === 'content' && (
          <div style={{ ...CARD, width: '100%' }}>
            <h3 style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 700, color: '#0f172a' }}>Reel-wise performance</h3>
            <p style={{ margin: '0 0 20px', fontSize: 13, color: '#64748b' }}>
              Recent reels ranked by lifetime views (any publish date). Meta does not expose per-reel views for a custom date window — use Performance for range totals.
            </p>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12, marginBottom: 24 }}>
              {[
                { label: 'Reels shown', value: fmtNum(reelSummary?.count) },
                { label: 'Lifetime views', value: fmtNum(reelSummary?.total_views) },
                { label: 'Median watch time', value: fmtWatch(reelSummary?.median_avg_watch_seconds) },
                { label: 'Median skip rate', value: fmtPct(reelSummary?.median_skip_rate) },
              ].map((item) => (
                <div key={item.label} style={{ background: '#f8fafc', borderRadius: 12, padding: '14px 16px' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#64748b', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{item.label}</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#0f172a', marginTop: 6 }}>{item.value}</div>
                </div>
              ))}
            </div>

            {reelBarData && <div style={{ height: 260, marginBottom: 24 }}><Bar data={reelBarData} options={barOptions} /></div>}

            {sortedReels.length === 0 ? (
              <p style={{ color: '#94a3b8', textAlign: 'center', padding: 24 }}>No reels found on this account yet.</p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {sortedReels.map((reel) => {
                  const open = openReelId === reel.id
                  const posted = reel.timestamp ? new Date(reel.timestamp).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : ''
                  return (
                    <article key={reel.id} style={{ border: '1px solid #e2e8f0', borderRadius: 12, overflow: 'hidden' }}>
                      <button
                        type="button"
                        onClick={() => setOpenReelId(open ? null : reel.id)}
                        style={{ width: '100%', display: 'flex', gap: 12, alignItems: 'center', padding: 12, border: 'none', background: '#fff', cursor: 'pointer', textAlign: 'left' }}
                      >
                        {reel.thumbnail_url ? <img src={reel.thumbnail_url} alt="" style={{ width: 56, height: 72, objectFit: 'cover', borderRadius: 8, background: '#f1f5f9' }} /> : <div style={{ width: 56, height: 72, borderRadius: 8, background: '#f1f5f9' }} />}
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ fontWeight: 700, color: '#0f172a', fontSize: 14 }}>{captionLabel(reel)}</div>
                          <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>{posted}</div>
                          <div style={{ fontSize: 12, color: '#334155', marginTop: 6 }}>{fmtNum(reel.views)} views · {fmtWatch(reel.avg_watch_seconds)} avg watch · skip {fmtPct(reel.skip_rate)}</div>
                        </div>
                        <i className={`fa-solid fa-chevron-${open ? 'up' : 'down'}`} style={{ color: '#94a3b8' }} />
                      </button>
                      {open && (
                        <div style={{ padding: '0 16px 16px', borderTop: '1px solid #f1f5f9' }}>
                          <div style={{ marginTop: 16 }}>
                            <RateRow label="Skip rate" value={reel.skip_rate} warn />
                            <RateRow label="Share rate" value={reel.share_rate} />
                            <RateRow label="Like rate" value={reel.like_rate} />
                            <RateRow label="Save rate" value={reel.save_rate} />
                            <RateRow label="Comment rate" value={reel.comment_rate} />
                          </div>
                        </div>
                      )}
                    </article>
                  )
                })}
              </div>
            )}

            {sortedReels.length > 0 && (
              <div style={{ marginTop: 24 }}>
                <h4 style={{ margin: '0 0 6px', fontSize: 15, fontWeight: 700, color: '#0f172a' }}>Reel-by-reel table</h4>
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 720, textAlign: 'left' }}>
                    <thead>
                      <tr style={{ borderBottom: '2px solid #f1f5f9' }}>
                        {[
                          { key: 'caption', label: 'Reel', sortable: false },
                          { key: 'views', label: 'Views', sortable: true },
                          { key: 'reach', label: 'Reach', sortable: true },
                          { key: 'avg_watch_seconds', label: 'Avg watch', sortable: true },
                          { key: 'skip_rate', label: 'Skip', sortable: true },
                          { key: 'likes', label: 'Likes', sortable: true },
                          { key: 'comments', label: 'Comments', sortable: true },
                          { key: 'shares', label: 'Shares', sortable: true },
                          { key: 'saved', label: 'Saves', sortable: true },
                        ].map((h) => (
                          <th key={h.key} style={{ padding: '10px 12px', fontSize: 11, fontWeight: 800, color: '#64748b', textTransform: 'uppercase' }}>
                            {h.sortable ? (
                              <button type="button" onClick={() => toggleSort(h.key)} style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', color: sortKey === h.key ? '#ff4d00' : '#64748b', fontWeight: 800, fontSize: 11, textTransform: 'uppercase' }}>
                                {h.label}{sortKey === h.key ? (sortDir === 'desc' ? ' ↓' : ' ↑') : ''}
                              </button>
                            ) : h.label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {sortedReels.map((reel, i) => (
                        <tr key={reel.id} style={{ background: i % 2 === 0 ? '#fff' : '#f8fafc', borderBottom: '1px solid #f1f5f9' }}>
                          <td style={{ padding: '10px 12px', fontSize: 13, fontWeight: 600, maxWidth: 220 }}>{captionLabel(reel)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtNum(reel.views)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtNum(reel.reach)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtWatch(reel.avg_watch_seconds)}</td>
                          <td style={{ padding: '10px 12px', color: skipColor(reel.skip_rate), fontWeight: 600 }}>{fmtPct(reel.skip_rate)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtNum(reel.likes)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtNum(reel.comments)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtNum(reel.shares)}</td>
                          <td style={{ padding: '10px 12px' }}>{fmtNum(reel.saved)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}

        {tab === 'insights' && (
          <div style={{ ...CARD, width: '100%' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 16, flexWrap: 'wrap', marginBottom: 16 }}>
              <div>
                <h3 style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 700, color: '#0f172a' }}>AI Insights</h3>
                <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>Auto-generated for {sinceDate} → {untilDate}. Highlights blind spots and opportunities.</p>
              </div>
              <button
                type="button"
                onClick={generateInsights}
                disabled={insightsLoading || loadingAnalytics || !fetchInsights}
                style={{ border: 'none', borderRadius: 8, padding: '10px 16px', cursor: insightsLoading ? 'wait' : 'pointer', background: '#ff4d00', color: '#fff', fontWeight: 700, fontSize: 13, opacity: insightsLoading || loadingAnalytics || !fetchInsights ? 0.6 : 1 }}
              >
                {insightsLoading ? <><i className="fa-solid fa-circle-notch fa-spin" style={{ marginRight: 8 }} />Refreshing…</> : 'Refresh insights'}
              </button>
            </div>

            {insightsError && <div style={{ marginBottom: 16, padding: 12, background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 8, color: '#991b1b', fontSize: 14 }}>{insightsError}</div>}
            {!insights && !insightsLoading && <div style={{ padding: '28px 12px', textAlign: 'center', color: '#64748b', fontSize: 14 }}>Generating insights from your current analytics range…</div>}

            {insights && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                {insights.summary && (
                  <div style={{ ...CARD, padding: 16 }}>
                    <div style={{ fontSize: 11, fontWeight: 800, color: '#64748b', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>Summary</div>
                    <p style={{ margin: 0, fontSize: 15, color: '#0f172a', lineHeight: 1.55 }}>{insights.summary}</p>
                  </div>
                )}

                {insights.whats_working?.length > 0 && (
                  <div style={{ ...CARD, padding: 16 }}>
                    <div style={{ fontSize: 11, fontWeight: 800, color: '#059669', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>What you are already doing well</div>
                    <ul style={{ margin: 0, paddingLeft: 18, color: '#0f172a', fontSize: 14, lineHeight: 1.55 }}>
                      {insights.whats_working.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                  </div>
                )}

                {insights.whats_leaking?.length > 0 && (
                  <div style={{ ...CARD, padding: 16 }}>
                    <div style={{ fontSize: 11, fontWeight: 800, color: '#d97706', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>What you might be missing</div>
                    <ul style={{ margin: 0, paddingLeft: 18, color: '#0f172a', fontSize: 14, lineHeight: 1.55 }}>
                      {insights.whats_leaking.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                  </div>
                )}

                {insights.opportunities?.length > 0 && (
                  <div style={{ ...CARD, padding: 16, borderColor: '#ffedd5', background: '#fffbeb' }}>
                    <div style={{ fontSize: 11, fontWeight: 800, color: '#ff4d00', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>Opportunities</div>
                    <ul style={{ margin: 0, paddingLeft: 18, color: '#0f172a', fontSize: 14, lineHeight: 1.55 }}>
                      {insights.opportunities.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                  </div>
                )}

                {insights.reel_callouts?.length > 0 && (
                  <div style={{ ...CARD, padding: 16 }}>
                    <div style={{ fontSize: 11, fontWeight: 800, color: '#7c5cbf', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>Reel callouts</div>
                    <ul style={{ margin: 0, paddingLeft: 18, color: '#0f172a', fontSize: 14, lineHeight: 1.55 }}>
                      {insights.reel_callouts.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                  </div>
                )}

                {insights.next_steps?.length > 0 && (
                  <div style={{ ...CARD, padding: 16 }}>
                    <div style={{ fontSize: 11, fontWeight: 800, color: '#0f172a', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: 8 }}>Next steps</div>
                    <ol style={{ margin: 0, paddingLeft: 18, color: '#0f172a', fontSize: 14, lineHeight: 1.55 }}>
                      {insights.next_steps.map((item) => <li key={item}>{item}</li>)}
                    </ol>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
