import { hasVideoFile, isoDate, isCompletedCard, normalizeDeliverables, stageReached } from '../components/tracker/trackerUtils'

export const PLANS = [
  {
    key: 'doctor_organic',
    label: 'Doctor Organic Plan',
    cadence: 'weekly',
    content_profession: 'doctor',
    deliverable_counts: ['long_video', 'short_video', 'static_post', 'blog', 'paid_ads'],
    hint: 'Weekly tracker. Keywords use Google Trends and a video map.',
  },
  {
    key: 'creator_weekly',
    label: 'Creator Weekly Plan',
    cadence: 'weekly',
    content_profession: 'creator',
    addable_card_types: ['long_video', 'short'],
    deliverable_counts: ['long_video', 'short_video'],
    hint: 'Weekly tracker. Keywords come from the niche, without Trends or a video map.',
  },
  {
    key: 'creator_monthly',
    label: 'Creator Monthly Plan',
    cadence: 'monthly',
    content_profession: 'creator',
    addable_card_types: ['short'],
    deliverable_counts: ['short_video'],
    hint: 'One month board. Short videos are added by hand. No weekly cards.',
  },
]

const ALIASES = {
  doctor: 'doctor_organic',
  doctor_organic: 'doctor_organic',
  organic_plan: 'doctor_organic',
  doctor_organic_plan: 'doctor_organic',
  creator: 'creator_weekly',
  creator_weekly: 'creator_weekly',
  creator_weekly_plan: 'creator_weekly',
  creator_monthly: 'creator_monthly',
  creator_monthly_plan: 'creator_monthly',
}

export function planKey(client) {
  const raw = String(client?.plan || client?.profession || 'doctor').trim().toLowerCase().replace(/[-\s]+/g, '_')
  return ALIASES[raw] || 'doctor_organic'
}

export function planOf(client) {
  const key = planKey(client)
  const known = PLANS.find((row) => row.key === key) || PLANS[0]
  const profile = client?.plan_profile || {}
  return {
    ...known,
    ...profile,
    key: profile.key || known.key,
    label: profile.label || known.label,
  }
}

export function isCreatorPlan(client) {
  return planOf(client).content_profession === 'creator'
}

export function isMonthlyPlan(client) {
  return planOf(client).cadence === 'monthly' || planOf(client).home_section === 'monthly'
}

export function shortVideoQuota(slots) {
  if (!Array.isArray(slots) || !slots.length) return 0
  return normalizeDeliverables(slots).filter((slot) => slot.type === 'video' && slot.format === 'short').length
}

export const CYCLE_DAYS = 30

function parseDay(value) {
  const raw = String(value || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return null
  const [year, month, day] = raw.split('-').map(Number)
  const date = new Date(year, month - 1, day)
  if (Number.isNaN(date.getTime())) return null
  return date
}

function asDay(value = new Date()) {
  if (value instanceof Date) {
    return new Date(value.getFullYear(), value.getMonth(), value.getDate())
  }
  return parseDay(value)
}

function daysBetween(from, to) {
  const start = Date.UTC(from.getFullYear(), from.getMonth(), from.getDate())
  const end = Date.UTC(to.getFullYear(), to.getMonth(), to.getDate())
  return Math.round((end - start) / 86400000)
}

export function cycleAnchor(client) {
  return parseDay(client?.verification_date) || parseDay(client?.onboarding_date)
}

export function cycleIndex(anchor, today = new Date()) {
  const start = asDay(anchor)
  const day = asDay(today)
  if (!start || !day) return 1
  const elapsed = daysBetween(start, day)
  if (elapsed < 0) return 1
  return Math.floor(elapsed / CYCLE_DAYS) + 1
}

export function cycleBounds(anchor, index) {
  const start = asDay(anchor)
  const n = Math.max(1, Number(index) || 1)
  if (!start) return null
  const from = new Date(start.getFullYear(), start.getMonth(), start.getDate() + (n - 1) * CYCLE_DAYS)
  const to = new Date(from.getFullYear(), from.getMonth(), from.getDate() + CYCLE_DAYS - 1)
  return { start: from, end: to }
}

export function cycleBoardKey(anchor, index) {
  const start = asDay(anchor)
  const offset = Math.max(1, Number(index) || 1) - 1
  const year = (start?.getFullYear() || new Date().getFullYear()) + Math.floor(offset / 12)
  return { year, month: (offset % 12) + 1 }
}

export function cycleIndexFromBoard(anchor, year, month) {
  const start = asDay(anchor)
  const baseYear = start?.getFullYear() || Number(year) || new Date().getFullYear()
  return (Number(year) - baseYear) * 12 + Number(month)
}

export function cycleFromSearch(searchParams, client, today = new Date()) {
  const current = cycleIndex(cycleAnchor(client), today)
  const cycle = Number(searchParams?.get?.('cycle') || 0)
  if (cycle >= 1) return cycle
  const year = Number(searchParams?.get?.('year') || 0)
  const month = Number(searchParams?.get?.('month') || 0)
  const fromBoard = cycleIndexFromBoard(cycleAnchor(client), year, month)
  if (year >= 2000 && month >= 1 && month <= 12 && fromBoard >= 1) return fromBoard
  return current
}

export function formatCycleRange(anchor, index) {
  const bounds = cycleBounds(anchor, index)
  if (!bounds) return ''
  const fmt = (date) => date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
  return `${fmt(bounds.start)} – ${fmt(bounds.end)}`
}

export function idealDone(total, verificationDate, today = new Date()) {
  const quota = Math.max(0, Number(total) || 0)
  const start = parseDay(verificationDate)
  if (!quota || !start) return 0
  const elapsed = daysBetween(start, asDay(today))
  if (elapsed <= 0) return 0
  const into = elapsed % CYCLE_DAYS
  if (!into) return 0
  return Math.min(quota, Math.floor((into * quota) / CYCLE_DAYS))
}

export function dueInDays(days, today = new Date()) {
  const next = new Date(today.getFullYear(), today.getMonth(), today.getDate() + Number(days || 0))
  return isoDate(next)
}

export function monthlyBoardMetrics(client, cards, today = new Date()) {
  const total = shortVideoQuota(client?.tracker_deliverables)
  const list = Array.isArray(cards) ? cards : []
  const stop = planOf(client).short_stops_at || 'video_edited'
  const completed = list.filter((card) => (
    card?.type === 'short'
      ? (stageReached(card, stop) || hasVideoFile(card))
      : isCompletedCard(card)
  )).length
  return {
    total,
    ideal: idealDone(total, client?.verification_date, today),
    completed,
    process: list.length - completed,
  }
}

export function renumberShortCards(cards, plan) {
  if (!plan?.numbered_short_titles) return cards
  const shorts = cards
    .filter((card) => card?.type === 'short')
    .slice()
    .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || ''))
      || String(a.id || '').localeCompare(String(b.id || '')))
  const titles = new Map(shorts.map((card, index) => [card.id, String(index + 1)]))
  return cards.map((card) => (
    titles.has(card.id) ? { ...card, title: titles.get(card.id) } : card
  ))
}
