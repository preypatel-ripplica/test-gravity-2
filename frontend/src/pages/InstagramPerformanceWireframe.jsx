import { useMemo, useState } from 'react'
import './InstagramPerformanceWireframe.css'

const TABS = ['Performance', 'Content', 'AI Insights']

const RANGES = [
  { id: 7, label: '7 days' },
  { id: 15, label: '15 days' },
  { id: 30, label: '30 days' },
  { id: 90, label: '3 months' },
]

const METRICS = [
  { id: 'reach', label: 'Reach', color: '#2864df' },
  { id: 'views', label: 'Views', color: '#7c5cbf' },
  { id: 'likes', label: 'Likes', color: '#c24141' },
  { id: 'engaged', label: 'Engaged', color: '#16845b' },
  { id: 'follows', label: 'Follows', color: '#b7791f' },
]

// Healthy rates as % of reach. Match these → ideal cone widths.
const FUNNEL_STANDARD = {
  reach: 100,
  engaged: 5,
  profile: 1.7,
  follow: 0.23,
}

// Ideal visual half-widths (centered) when rates match the standard.
const FUNNEL_IDEAL = {
  reach: 100,
  engaged: 58,
  profile: 28,
  follow: 12,
}

const DEMO = {
  7: {
    kpis: [
      { id: 'reach', label: 'Reach', value: 820, delta: 12 },
      { id: 'views', label: 'Views', value: 2140, delta: 8 },
      { id: 'likes', label: 'Likes', value: 96, delta: -4 },
      { id: 'engaged', label: 'Engaged', value: 38, delta: 6 },
      { id: 'follows', label: 'Follows', value: 2, delta: 0 },
    ],
    series: {
      reach: [40, 90, 55, 120, 70, 210, 235],
      views: [90, 180, 140, 260, 190, 480, 800],
      likes: [4, 9, 6, 14, 8, 28, 27],
      engaged: [2, 4, 3, 7, 4, 9, 9],
      follows: [0, 0, 0, 1, 0, 1, 0],
    },
    funnel: { reach: 820, engaged: 38, profile: 14, follow: 2 },
  },
  15: {
    kpis: [
      { id: 'reach', label: 'Reach', value: 1840, delta: -6 },
      { id: 'views', label: 'Views', value: 4020, delta: -2 },
      { id: 'likes', label: 'Likes', value: 168, delta: 3 },
      { id: 'engaged', label: 'Engaged', value: 74, delta: -1 },
      { id: 'follows', label: 'Follows', value: 4, delta: -20 },
    ],
    series: {
      reach: [80, 60, 95, 110, 70, 140, 90, 55, 200, 160, 120, 85, 190, 220, 265],
      views: [160, 130, 210, 240, 150, 300, 190, 120, 460, 350, 260, 180, 420, 500, 650],
      likes: [6, 5, 8, 12, 7, 16, 9, 4, 22, 18, 11, 7, 20, 24, 28],
      engaged: [3, 2, 4, 5, 3, 7, 4, 2, 10, 8, 5, 3, 9, 11, 12],
      follows: [0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1, 0],
    },
    funnel: { reach: 1840, engaged: 74, profile: 22, follow: 4 },
  },
  30: {
    kpis: [
      { id: 'reach', label: 'Reach', value: 268, delta: -98 },
      { id: 'views', label: 'Views', value: 561, delta: -92 },
      { id: 'likes', label: 'Likes', value: 24, delta: -40 },
      { id: 'engaged', label: 'Engaged', value: 12, delta: 4 },
      { id: 'follows', label: 'Follows', value: 0, delta: null },
    ],
    series: {
      reach: [8, 6, 12, 9, 5, 18, 40, 22, 14, 11, 7, 9, 16, 28, 20, 8, 6, 10, 15, 12, 9, 7, 11, 14, 8, 6, 5, 4, 3, 2],
      views: [12, 10, 20, 16, 9, 30, 70, 40, 28, 22, 14, 18, 32, 55, 42, 16, 12, 20, 30, 24, 18, 14, 22, 28, 16, 12, 10, 8, 6, 4],
      likes: [1, 0, 1, 1, 0, 2, 4, 2, 1, 1, 0, 1, 2, 3, 2, 1, 0, 1, 1, 1, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0],
      engaged: [0, 0, 1, 0, 0, 1, 2, 1, 0, 1, 0, 0, 1, 1, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0],
      follows: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    },
    funnel: { reach: 268, engaged: 12, profile: 5, follow: 0 },
  },
  90: {
    kpis: [
      { id: 'reach', label: 'Reach', value: 12400, delta: 18 },
      { id: 'views', label: 'Views', value: 28600, delta: 22 },
      { id: 'likes', label: 'Likes', value: 940, delta: 9 },
      { id: 'engaged', label: 'Engaged', value: 510, delta: 11 },
      { id: 'follows', label: 'Follows', value: 28, delta: 14 },
    ],
    series: {
      reach: sampleSeries(90, 40, 280),
      views: sampleSeries(90, 90, 650),
      likes: sampleSeries(90, 2, 28),
      engaged: sampleSeries(90, 1, 14),
      follows: sampleSeries(90, 0, 2),
    },
    funnel: { reach: 12400, engaged: 510, profile: 180, follow: 28 },
  },
}

function sampleSeries(n, lo, hi) {
  const out = []
  for (let i = 0; i < n; i += 1) {
    const wave = Math.sin(i / 7) * 0.35 + Math.sin(i / 3) * 0.2
    const mid = (lo + hi) / 2
    const span = (hi - lo) / 2
    out.push(Math.max(0, Math.round(mid + span * wave + ((i * 17) % 9) - 4)))
  }
  return out
}

function nfmt(n) {
  if (n == null) return '—'
  return Number(n).toLocaleString('en-IN')
}

function dayLabels(days) {
  const out = []
  const end = new Date()
  for (let i = days - 1; i >= 0; i -= 1) {
    const d = new Date(end)
    d.setDate(end.getDate() - i)
    out.push(d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }))
  }
  return out
}

function clamp(n, lo, hi) {
  return Math.max(lo, Math.min(hi, n))
}

function funnelSteps(values) {
  const reach = Math.max(Number(values.reach) || 0, 0)
  const steps = [
    { id: 'reach', label: 'Reached', value: reach },
    { id: 'engaged', label: 'Engaged', value: Math.max(Number(values.engaged) || 0, 0) },
    { id: 'profile', label: 'Profile', value: Math.max(Number(values.profile) || 0, 0) },
    { id: 'follow', label: 'Followed', value: Math.max(Number(values.follow) || 0, 0) },
  ]
  return steps.map((step) => {
    const actualPct = reach > 0 ? (step.value / reach) * 100 : 0
    const standardPct = FUNNEL_STANDARD[step.id]
    const ratio = standardPct > 0 ? actualPct / standardPct : 1
    const width = FUNNEL_IDEAL[step.id] * clamp(ratio, 0.18, 1.35)
    return {
      ...step,
      actualPct,
      standardPct,
      ratio,
      width,
      idealWidth: FUNNEL_IDEAL[step.id],
    }
  })
}

function Chart({ series, labels, active, hover, onHover }) {
  const w = 720
  const h = 220
  const pad = { t: 16, r: 48, b: 28, l: 8 }
  const plotW = w - pad.l - pad.r
  const plotH = h - pad.t - pad.b
  const activeMetrics = METRICS.filter((m) => active[m.id])
  const max = Math.max(1, ...activeMetrics.flatMap((m) => series[m.id] || [0]))
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => Math.round(max * t))
  const xAt = (i) => pad.l + (labels.length <= 1 ? plotW / 2 : (i / (labels.length - 1)) * plotW)
  const yAt = (v) => pad.t + (1 - v / max) * plotH

  const paths = activeMetrics.map((m) => {
    const values = series[m.id] || []
    if (!values.length) return null
    let d = `M ${xAt(0).toFixed(1)} ${yAt(values[0]).toFixed(1)}`
    for (let i = 1; i < values.length; i += 1) {
      d += ` L ${xAt(i).toFixed(1)} ${yAt(values[i]).toFixed(1)}`
    }
    return { ...m, d, values }
  }).filter(Boolean)

  const hi = hover == null ? null : clamp(hover, 0, labels.length - 1)
  const tipX = hi == null ? 0 : xAt(hi)
  const tipSide = tipX > w * 0.62 ? 'left' : 'right'

  return (
    <div className="igw-chart-frame">
      <svg
        className="igw-chart"
        viewBox={`0 0 ${w} ${h}`}
        role="img"
        aria-label="Account metrics over time"
        onMouseLeave={() => onHover(null)}
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect()
          const x = ((e.clientX - rect.left) / rect.width) * w
          const i = labels.length <= 1
            ? 0
            : Math.round(((x - pad.l) / plotW) * (labels.length - 1))
          onHover(clamp(i, 0, labels.length - 1))
        }}
      >
        {yTicks.map((tick) => (
          <g key={tick}>
            <line x1={pad.l} x2={w - pad.r} y1={yAt(tick)} y2={yAt(tick)} className="igw-grid" />
            <text x={w - pad.r + 6} y={yAt(tick) + 3} className="igw-axis">{nfmt(tick)}</text>
          </g>
        ))}
        {paths.map((p) => (
          <path key={p.id} d={p.d} fill="none" stroke={p.color} strokeWidth="2.5" />
        ))}
        {hi != null ? (
          <line x1={tipX} x2={tipX} y1={pad.t} y2={h - pad.b} className="igw-cross" />
        ) : null}
        {labels.filter((_, i) => {
          if (labels.length <= 6) return true
          const step = Math.ceil(labels.length / 5)
          return i % step === 0 || i === labels.length - 1
        }).map((label) => {
          const i = labels.indexOf(label)
          return (
            <text key={`${label}-${i}`} x={xAt(i)} y={h - 6} textAnchor="middle" className="igw-axis">
              {label}
            </text>
          )
        })}
      </svg>
      {hi != null ? (
        <div className={`igw-tip igw-tip-${tipSide}`} style={{ left: `${(tipX / w) * 100}%` }}>
          <strong>{labels[hi]}</strong>
          {paths.map((p) => (
            <div key={p.id}>
              <i style={{ background: p.color }} />
              {p.label}: {nfmt(p.values[hi] || 0)}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}

function Funnel({ values }) {
  const steps = useMemo(() => funnelSteps(values), [values])
  const leak = useMemo(() => {
    let worst = -1
    let drop = -1
    let fromPrev = null
    for (let i = 1; i < steps.length; i += 1) {
      const prev = steps[i - 1].value || 0
      const cur = steps[i].value || 0
      const lost = prev > 0 ? 1 - cur / prev : 0
      if (lost > drop) {
        drop = lost
        worst = i
        fromPrev = prev > 0 ? (cur / prev) * 100 : 0
      }
    }
    if (worst < 1) return null
    return {
      index: worst,
      from: steps[worst - 1],
      to: steps[worst],
      ofPrev: fromPrev,
    }
  }, [steps])

  const vbW = 520
  const vbH = 260
  const stageH = vbH / steps.length
  const cx = vbW / 2 - 36
  const fillFor = (i) => (leak && i === leak.index
    ? '#d97706'
    : ['#3b82f6', '#2563eb', '#1d4ed8', '#1e40af'][i] || '#2563eb')

  const polys = steps.map((step, i) => {
    const next = steps[i + 1]
    const topW = (step.width / 100) * vbW
    const botW = next ? (next.width / 100) * vbW : Math.max(topW * 0.55, 28)
    const y0 = i * stageH
    const y1 = (i + 1) * stageH
    const points = [
      [cx - topW / 2, y0],
      [cx + topW / 2, y0],
      [cx + botW / 2, y1],
      [cx - botW / 2, y1],
    ].map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
    const midW = Math.min(topW, botW)
    // Narrow tip (Followed, etc.): label outside the cone so the number is readable.
    const outside = midW < 120
    const showRate = step.id !== 'reach' && (outside || midW > 90)
    return {
      ...step,
      i,
      points,
      y0,
      y1,
      topW,
      botW,
      midW,
      fill: fillFor(i),
      outside,
      showRate,
      rateText: step.id === 'reach'
        ? null
        : `${step.actualPct.toFixed(1)}% · std ${step.standardPct}%`,
    }
  })

  const ghostEdge = (widthPct, y) => {
    const half = ((widthPct / 100) * vbW) / 2
    return [cx - half, cx + half, y]
  }
  const ghostPts = []
  steps.forEach((step, i) => {
    const next = steps[i + 1]
    const y0 = i * stageH
    const y1 = (i + 1) * stageH
    const top = ghostEdge(step.idealWidth, y0)
    const bot = ghostEdge(next ? next.idealWidth : step.idealWidth * 0.55, y1)
    if (i === 0) ghostPts.push({ lx: top[0], rx: top[1], y: top[2] })
    ghostPts.push({ lx: bot[0], rx: bot[1], y: bot[2] })
  })
  const ghostPath = [
    `M ${ghostPts[0].lx.toFixed(1)} ${ghostPts[0].y.toFixed(1)}`,
    ...ghostPts.slice(1).map((p) => `L ${p.lx.toFixed(1)} ${p.y.toFixed(1)}`),
    ...[...ghostPts].reverse().map((p) => `L ${p.rx.toFixed(1)} ${p.y.toFixed(1)}`),
    'Z',
  ].join(' ')

  const leakLine = leak
    ? `Biggest leak: ${leak.from.label} → ${leak.to.label}. ${leak.ofPrev.toFixed(1)}% of the step above made it · ${leak.to.actualPct.toFixed(2)}% of reach vs ${leak.to.standardPct}% standard.`
    : null

  return (
    <div className="igw-funnel">
      <div className="igw-funnel-visual">
        <svg viewBox={`0 0 ${vbW} ${vbH}`} className="igw-funnel-svg" role="img" aria-label="Conversion funnel">
          <path d={ghostPath} className="igw-funnel-ghost" />
          {polys.map((p) => (
            <polygon key={p.id} points={p.points} fill={p.fill} />
          ))}
          {polys.map((p) => {
            const midY = (p.y0 + p.y1) / 2
            if (p.outside) {
              const edge = cx + Math.max(p.topW, p.botW) / 2 + 14
              const lineX = cx + Math.min(p.topW, p.botW) / 2 + 2
              return (
                <g key={`${p.id}-label`}>
                  <line
                    x1={lineX}
                    y1={midY}
                    x2={edge}
                    y2={midY}
                    className="igw-funnel-leader"
                  />
                  <text
                    x={edge + 4}
                    y={p.showRate ? midY - 6 : midY}
                    textAnchor="start"
                    dominantBaseline="middle"
                    className="igw-funnel-label-out"
                  >
                    {p.label} · {nfmt(p.value)}
                  </text>
                  {p.showRate ? (
                    <text
                      x={edge + 4}
                      y={midY + 10}
                      textAnchor="start"
                      dominantBaseline="middle"
                      className="igw-funnel-sub-out"
                    >
                      {p.rateText}
                    </text>
                  ) : null}
                </g>
              )
            }
            return (
              <g key={`${p.id}-label`}>
                <text
                  x={cx}
                  y={p.showRate ? midY - 6 : midY}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  className="igw-funnel-label"
                >
                  {p.label} · {nfmt(p.value)}
                </text>
                {p.showRate ? (
                  <text
                    x={cx}
                    y={midY + 10}
                    textAnchor="middle"
                    dominantBaseline="middle"
                    className="igw-funnel-sub"
                  >
                    {p.rateText}
                  </text>
                ) : null}
              </g>
            )
          })}
        </svg>
        <div className="igw-funnel-legend">
          <span><i className="ghost" /> Healthy cone</span>
          <span><i className="fill" /> Your account</span>
          {leak ? <span><i className="leak" /> Biggest drop</span> : null}
        </div>
        {leakLine ? <p className="igw-funnel-callout">{leakLine}</p> : null}
      </div>
    </div>
  )
}

export default function InstagramPerformanceWireframe() {
  const [tab, setTab] = useState('Performance')
  const [range, setRange] = useState(30)
  const [active, setActive] = useState({
    reach: true,
    views: true,
    likes: false,
    engaged: false,
    follows: false,
  })
  const [hover, setHover] = useState(null)
  const demo = DEMO[range]
  const labels = useMemo(() => dayLabels(range), [range])

  function toggle(id) {
    setActive((prev) => {
      const on = Object.values(prev).filter(Boolean).length
      if (prev[id] && on <= 1) return prev
      return { ...prev, [id]: !prev[id] }
    })
  }

  return (
    <section className="igw">
      <header className="igw-top">
        <div>
          <div className="igw-kicker">Wireframe · Instagram account</div>
          <h1>Social performance</h1>
          <p className="igw-sub">Whole account. Sample data.</p>
        </div>
        <div className="igw-ranges" role="tablist" aria-label="Date range">
          {RANGES.map((r) => (
            <button
              key={r.id}
              type="button"
              role="tab"
              aria-selected={range === r.id}
              className={range === r.id ? 'on' : ''}
              onClick={() => { setRange(r.id); setHover(null) }}
            >
              {r.label}
            </button>
          ))}
        </div>
      </header>

      <div className="igw-tabs" role="tablist" aria-label="Dashboard sections">
        {TABS.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={tab === name}
            className={tab === name ? 'on' : ''}
            onClick={() => setTab(name)}
          >
            {name}
          </button>
        ))}
      </div>

      {tab !== 'Performance' ? (
        <div className="igw-card igw-placeholder">
          <h2>{tab}</h2>
          <p>Reserved. Wireframe this after Performance is solid.</p>
        </div>
      ) : (
        <>
          <div className="igw-card igw-trend">
            <div className="igw-metric-row" role="group" aria-label="Metrics on chart">
              {demo.kpis.map((k) => {
                const meta = METRICS.find((m) => m.id === k.id)
                const on = active[k.id]
                return (
                  <button
                    key={k.id}
                    type="button"
                    className={`igw-metric ${on ? 'on' : ''}`}
                    aria-pressed={on}
                    onClick={() => toggle(k.id)}
                  >
                    <span className="igw-metric-label">
                      <i style={{ background: meta?.color }} />
                      {k.label}
                    </span>
                    <strong>{nfmt(k.value)}</strong>
                    {k.delta == null ? (
                      <em>No previous</em>
                    ) : (
                      <em className={k.delta < 0 ? 'down' : k.delta > 0 ? 'up' : ''}>
                        {k.delta > 0 ? '↗' : k.delta < 0 ? '↘' : '→'} {Math.abs(k.delta)}%
                      </em>
                    )}
                  </button>
                )
              })}
            </div>
            <Chart
              series={demo.series}
              labels={labels}
              active={active}
              hover={hover}
              onHover={setHover}
            />
          </div>

          <div className="igw-card">
            <div className="igw-card-head">
              <h2>Conversion funnel</h2>
              <span className="igw-muted">Dashed outline = healthy standard</span>
            </div>
            <Funnel values={demo.funnel} />
          </div>
        </>
      )}
    </section>
  )
}
