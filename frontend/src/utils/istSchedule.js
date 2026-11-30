/** Schedule times are IST (Asia/Kolkata) wall clock, stored as naive YYYY-MM-DDTHH:mm[:ss]. */

const IST = 'Asia/Kolkata'

function istParts(date = new Date()) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-GB', {
      timeZone: IST,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    })
      .formatToParts(date)
      .filter((p) => p.type !== 'literal')
      .map((p) => [p.type, p.value]),
  )
  return {
    year: parts.year,
    month: parts.month,
    day: parts.day,
    hour: parts.hour === '24' ? '00' : parts.hour,
    minute: parts.minute,
  }
}

/** datetime-local value in IST: YYYY-MM-DDTHH:mm */
export function toIstInputValue(date = new Date()) {
  const p = istParts(date)
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`
}

/** Tomorrow HH:mm IST (common static / reel default). */
export function defaultIstSchedTomorrow(hour = 9, minute = 0) {
  const p = istParts(new Date())
  const base = new Date(`${p.year}-${p.month}-${p.day}T00:00:00+05:30`)
  base.setTime(base.getTime() + 864e5)
  const tp = istParts(base)
  const hh = String(hour).padStart(2, '0')
  const mm = String(minute).padStart(2, '0')
  return `${tp.year}-${tp.month}-${tp.day}T${hh}:${mm}`
}

/** Preset relative to "now" in IST wall clock (Today 7pm / Tomorrow 8am). */
export function istPresetInput(kind) {
  const p = istParts(new Date())
  if (kind === 'eve') {
    return `${p.year}-${p.month}-${p.day}T19:00`
  }
  if (kind === 'tom') {
    const base = new Date(`${p.year}-${p.month}-${p.day}T00:00:00+05:30`)
    base.setTime(base.getTime() + 864e5)
    const tp = istParts(base)
    return `${tp.year}-${tp.month}-${tp.day}T08:00`
  }
  return toIstInputValue(new Date())
}

/** Stored / API scheduled_at from datetime-local (adds :00). */
export function inputToScheduledAt(value) {
  const v = String(value || '').trim()
  if (!v) return ''
  return v.length === 16 ? `${v}:00` : v
}

/** datetime-local value from stored scheduled_at (IST wall clock). */
export function scheduledAtToInput(raw) {
  const s = String(raw || '').trim()
  if (!s) return ''
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(s)) return s.slice(0, 16)
  const d = parseIstWallClock(s)
  return d ? toIstInputValue(d) : ''
}

/** Parse naive IST (or offset) string to Date. */
export function parseIstWallClock(raw) {
  if (!raw) return null
  const s = String(raw).trim()
  let iso = s
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(s)) iso = `${s}:00+05:30`
  else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(s)) iso = `${s}+05:30`
  else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+$/.test(s)) iso = `${s}+05:30`
  else iso = s.replace('Z', '+00:00')
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

export function dayKeyFromScheduledAt(raw) {
  const m = String(raw || '').match(/^(\d{4}-\d{2}-\d{2})/)
  if (m) return m[1]
  const d = parseIstWallClock(raw)
  if (!d) return null
  return toIstInputValue(d).slice(0, 10)
}

export function istTodayKey() {
  return toIstInputValue(new Date()).slice(0, 10)
}

export const IST_SCHEDULE_HINT = 'Time is IST (India). Publishes within about 15 minutes of this time.'
