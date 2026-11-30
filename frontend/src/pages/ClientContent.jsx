import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import api from '../api'
import InstagramAnalyticsDashboard from '../components/InstagramAnalyticsDashboard'
import { loadDraftLibrary, saveDraftLibrary } from '../utils/videoDraftStore'
import {
  defaultIstSchedTomorrow,
  inputToScheduledAt,
  istPresetInput,
  IST_SCHEDULE_HINT,
  toIstInputValue,
} from '../utils/istSchedule'
import './ClientContent.css'

const DATA = {
  profile: {
    name: 'Dr Vikram',
    specialty: 'Spine & Orthopaedics',
    designation: 'Consultant Surgeon',
    topics: [
      { n: 'Back & nerve pain', k: ['कमर', 'nerve', 'sciatica', 'slip disc', 'back'] },
      { n: 'Scans & MRI', k: ['mri', 'scan', 'facet', 'x-ray'] },
      { n: 'Knee pain', k: ['knee', 'घुटन'] },
      { n: 'Surgery recovery', k: ['surgery', 'recovery'] },
      { n: 'Arthritis myths', k: ['arthritis', 'myth'] },
      { n: 'Neck & posture', k: ['neck', 'posture', 'cervical'] },
    ],
  },
  ig: {
    days: ['20 Nov', '21 Nov', '22 Nov', '23 Nov', '24 Nov', '25 Nov', '26 Nov'],
    reach: [1230, 740, 971, 2313, 1448, 692, 616],
    follows: [0, 0, 1, 5, 3, 0, 0],
    views: 10144, fol: 319, non: 9819, reached: 6047, engaged: 69, inter: 84, likes: 52, comments: 0, shares: 8, saves: 13, pv: 28, nf: 9,
  },
  posts: [
    { id: 1, ch: 'Instagram', title: 'दर्द पैर में… लेकिन वजह कमर की nerve?', date: '23 Nov', views: 1633, reach: 1412, w: 17.7, skip: 63.4, likes: 18, comments: 0, shares: 2, saves: 8 },
    { id: 2, ch: 'Instagram', title: 'MRI में Facet Joints का घिसाव दिखा है—तो क…', date: '24 Nov', views: 579, reach: 515, w: 8.4, skip: 54.9, likes: 7, comments: 0, shares: 0, saves: 1 },
    { id: 3, ch: 'YouTube', title: 'Slip disc: operation ya exercise?', date: 'sample', views: 18200, likes: 640, comments: 31, shares: 120, sample: 1 },
    { id: 4, ch: 'YouTube', title: 'Does an MRI always show the real problem?', date: 'sample', views: 6100, likes: 190, comments: 12, shares: 40, sample: 1 },
    { id: 5, ch: 'YouTube', title: 'Knee clicking: when to worry', date: 'sample', views: 4300, likes: 130, comments: 9, shares: 22, sample: 1 },
    { id: 6, ch: 'YouTube', title: 'Arthritis myths doctors hear daily', date: 'sample', views: 2900, likes: 70, comments: 4, shares: 9, sample: 1 },
  ],
}

DATA.posts.forEach((p) => {
  p.topic = (DATA.profile.topics.find((o) => o.k.some((k) => p.title.toLowerCase().includes(k))) || { n: 'Other' }).n
})

const STEPS = [['Ideate', 'Sparks to commit'], ['Script', 'Your words'], ['Resources', 'Voice and images'], ['Plan', 'Shot by shot'], ['Review', 'Watch the cut'], ['Publish', 'Post it yourself']]
/** Real sample cut served by Vite from /public/samples (works offline). */
const SAMPLE_EDITOR_CUT = '/samples/editor-cut.mp4'
/** Placeholder reels shown in Review while the real editor cut is in progress. */
const SAMPLE_REELS = [
  { id: 'r1', label: 'Reel 1', caption: 'Hook · open strong' },
  { id: 'r2', label: 'Reel 2', caption: 'Problem · make it real' },
  { id: 'r3', label: 'Reel 3', caption: 'Insight · the turn' },
  { id: 'r4', label: 'Reel 4', caption: 'Proof · show it' },
  { id: 'r5', label: 'Reel 5', caption: 'CTA · what next' },
]
let editorCutTimer = null
function fmtCutTime(sec) {
  const s = Math.max(0, Math.floor(sec || 0))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}
function sampleCutUrl(revised = false) {
  // Cache-bust so “ask for changes” clearly reloads a fresh editor cut.
  return `${SAMPLE_EDITOR_CUT}?v=${(bag.rev || 0) + (revised ? 1 : 0)}`
}
function sampleReelUrl(reelId, revised = false) {
  return `${SAMPLE_EDITOR_CUT}?reel=${encodeURIComponent(reelId)}&v=${(bag.rev || 0) + (revised ? 1 : 0)}`
}
function deliverEditorCut(redraw, { revised = false } = {}) {
  if (editorCutTimer) { clearTimeout(editorCutTimer); editorCutTimer = null }
  bag.url = sampleCutUrl(revised)
  bag.cutSec = 0
  bag.st = 'returned'
  bag.max = Math.max(bag.max || 0, 4)
  bag.step = 4
  if (revised) {
    bag.chat = [...(bag.chat || []).slice(-30), { r: 'a', t: `Editor sent cut v${(bag.rev || 0) + 1}. Review again, then accept or ask for more changes.` }]
  } else {
    bag.chat = [...(bag.chat || []).slice(-30), { r: 'a', t: 'Editor uploaded the cut. Watch it, add notes if needed, then accept or ask for changes.' }]
  }
  redraw()
}
function queueEditorCut(redraw, { revised = false, delayMs = 900 } = {}) {
  if (editorCutTimer) clearTimeout(editorCutTimer)
  bag.url = null
  bag.st = 'requested'
  bag.max = Math.max(bag.max || 0, 4)
  redraw()
  editorCutTimer = setTimeout(() => {
    editorCutTimer = null
    if (bag.st !== 'requested') return
    deliverEditorCut(redraw, { revised })
  }, delayMs)
}
const IDEATE_PHASES = [
  ['sparks', 'Sparks', 'Gather fuel'],
  ['board', 'Board', 'Diverge'],
  ['shortlist', 'Shortlist', 'Converge'],
  ['commit', 'Commit', 'Lock format'],
]
const LANG_OPTIONS = [
  ['english', 'English'],
  ['hinglish', 'Hinglish'],
  ['hindi', 'Hindi'],
]
function blankPiece(partial = {}) {
  const id = partial.id || `p${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`
  const step = Number(partial.step)
  const max = Number(partial.max)
  return {
    id,
    title: partial.title || 'New video',
    updatedAt: Number(partial.updatedAt) || Date.now(),
    step: Number.isFinite(step) ? step : 0,
    max: Math.max(Number.isFinite(max) ? max : 0, Number.isFinite(step) ? step : 0),
    follow: partial.follow ?? null,
    topic: partial.topic ?? null,
    dropped: Array.isArray(partial.dropped) ? partial.dropped : [],
    script: Array.isArray(partial.script) ? partial.script : [],
    voice: typeof partial.voice === 'string' ? partial.voice : null,
    rec: false,
    recMs: 0,
    imgs: Array.isArray(partial.imgs) ? partial.imgs : [],
    shots: Array.isArray(partial.shots) ? partial.shots : [],
    planMode: partial.planMode === 'editor' || partial.planMode === 'self' ? partial.planMode : '',
    st: partial.st || 'draft',
    rev: Number(partial.rev) || 0,
    url: typeof partial.url === 'string' ? partial.url : null,
    notes: Array.isArray(partial.notes) ? partial.notes : [],
    prop: partial.prop ?? null,
    conn: partial.conn && typeof partial.conn === 'object' ? partial.conn : {},
    ideatePhase: partial.ideatePhase || 'sparks',
    sparks: {
      seed: partial.sparks?.seed || '',
      audience: partial.sparks?.audience || '',
      hitIds: Array.isArray(partial.sparks?.hitIds) ? partial.sparks.hitIds : [],
      themes: Array.isArray(partial.sparks?.themes) ? partial.sparks.themes : [],
      language: partial.sparks?.language || 'english',
    },
    board: Array.isArray(partial.board) ? partial.board : [],
    bank: Array.isArray(partial.bank) ? partial.bank : [],
    shortlist: Array.isArray(partial.shortlist) ? partial.shortlist : [],
    committed: partial.committed || null,
    remixFrom: '',
    cluster: partial.cluster || '',
    videoType: partial.videoType || '',
    length: partial.length || 'Short',
    opening: partial.opening || '',
    suggestion: partial.suggestion || null,
    ideas: Array.isArray(partial.ideas) ? partial.ideas : [],
    pick: Number(partial.pick) || 0,
    sections: Array.isArray(partial.sections) ? partial.sections : [],
    focus: partial.focus || '',
    busy: '',
    chat: Array.isArray(partial.chat) && partial.chat.length
      ? partial.chat
      : [{ r: 'a', t: 'Start with Sparks — pick a language, add your idea or audience notes, then brainstorm.' }],
    pub: partial.pub && typeof partial.pub === 'object'
      ? partial.pub
      : { title: '', cap: '', cover: 0, ch: {}, time: '', done: false },
  }
}
const library = { clientId: '', activeId: '', pieces: [], ready: false }
let bag = blankPiece()
let ideaSeq = 0
let recTimer = null
function nextIdeaId() { ideaSeq += 1; return `a${ideaSeq}` }
function pieceTitle(p) {
  return (p.suggestion?.line || p.committed?.text || p.cluster || p.title || 'New video').replace(/\s+/g, ' ').trim().slice(0, 72) || 'New video'
}
function syncBagIntoLibrary() {
  if (!bag?.id) return
  const idx = library.pieces.findIndex((p) => p.id === bag.id)
  bag.title = pieceTitle(bag)
  bag.updatedAt = Date.now()
  if (idx >= 0) library.pieces[idx] = bag
  else {
    library.pieces = [bag, ...library.pieces]
    library.activeId = bag.id
  }
  if (!library.activeId) library.activeId = bag.id
}
function serializePiece(p) {
  return {
    id: p.id,
    title: pieceTitle(p),
    updatedAt: p.updatedAt || Date.now(),
    step: Number(p.step) || 0,
    max: Math.max(Number(p.max) || 0, Number(p.step) || 0),
    follow: p.follow ?? null,
    topic: p.topic ?? null,
    dropped: Array.isArray(p.dropped) ? p.dropped : [],
    script: Array.isArray(p.script) ? p.script : [],
    voice: typeof p.voice === 'string' ? p.voice : null,
    imgs: Array.isArray(p.imgs) ? p.imgs : [],
    url: typeof p.url === 'string' ? p.url : null,
    st: p.st || 'draft',
    rev: Number(p.rev) || 0,
    notes: Array.isArray(p.notes) ? p.notes : [],
    prop: p.prop ?? null,
    conn: p.conn && typeof p.conn === 'object' ? p.conn : {},
    ideatePhase: p.ideatePhase || 'sparks',
    sparks: {
      seed: p.sparks?.seed || '',
      audience: p.sparks?.audience || '',
      hitIds: Array.isArray(p.sparks?.hitIds) ? p.sparks.hitIds : [],
      themes: Array.isArray(p.sparks?.themes) ? p.sparks.themes : [],
      language: p.sparks?.language || 'english',
    },
    board: Array.isArray(p.board) ? p.board : [],
    bank: Array.isArray(p.bank) ? p.bank : [],
    shortlist: Array.isArray(p.shortlist) ? p.shortlist : [],
    committed: p.committed || null,
    cluster: p.cluster || '',
    videoType: p.videoType || '',
    length: p.length || 'Short',
    opening: p.opening || '',
    suggestion: p.suggestion || null,
    ideas: Array.isArray(p.ideas) ? p.ideas : [],
    pick: Number(p.pick) || 0,
    sections: Array.isArray(p.sections) ? p.sections : [],
    focus: p.focus || '',
    chat: Array.isArray(p.chat) ? p.chat.slice(-40) : [],
    shots: Array.isArray(p.shots) ? p.shots : [],
    planMode: p.planMode === 'editor' || p.planMode === 'self' ? p.planMode : '',
    pub: p.pub && typeof p.pub === 'object' ? p.pub : { title: '', cap: '', cover: 0, ch: {}, time: '', done: false },
  }
}
function persistLibrary() {
  if (!library.clientId || !library.ready) return Promise.resolve(false)
  syncBagIntoLibrary()
  const payload = {
    activeId: library.activeId,
    pieces: library.pieces.map(serializePiece),
    savedAt: Date.now(),
  }
  // Awaitable durable write (IDB primary + localStorage mirror, merge-safe)
  const pending = saveDraftLibrary(library.clientId, payload).then((ok) => {
    library.savedOk = ok
    library.savedAt = Date.now()
    bumpRelay()
    return ok
  })
  library._persistP = pending
  return pending
}
async function loadLibrary(clientId, loadGen = null) {
  if (!clientId) return false
  library.clientId = clientId
  library.ready = false
  library.savedOk = true
  const stored = await loadDraftLibrary(clientId)
  if (loadGen != null && library._loadGen !== loadGen) return false
  if (stored?.pieces?.length) {
    library.pieces = stored.pieces.map((p) => blankPiece(p))
    library.activeId = stored.activeId
    bag = library.pieces.find((p) => p.id === library.activeId) || library.pieces[0]
    library.ready = true
    library.savedAt = stored.savedAt || Date.now()
    return true
  }
  // Never invent a blank shell until disk is confirmed empty for this load generation.
  bag = blankPiece()
  library.pieces = [bag]
  library.activeId = bag.id
  library.ready = true
  library.savedAt = Date.now()
  // Do not write empty shells to disk — first real edit/persist will save.
  return true
}
let bumpRelay = () => {}
function selectPiece(id, redraw) {
  if (!id || id === library.activeId) return
  persistLibrary()
  const next = library.pieces.find((p) => p.id === id)
  if (!next) return
  if (bag.rec && recTimer) {
    clearInterval(recTimer)
    recTimer = null
  }
  bag = next
  bag.rec = false
  bag.busy = ''
  library.activeId = bag.id
  persistLibrary()
  redraw()
}
function createPiece(redraw) {
  persistLibrary()
  bag = blankPiece({ title: `Video ${library.pieces.length + 1}` })
  library.pieces = [bag, ...library.pieces]
  library.activeId = bag.id
  persistLibrary()
  redraw()
}
function goStep(step, redraw) {
  bag.step = step
  bag.max = Math.max(bag.max || 0, step)
  redraw({ skipPersist: true })
  persistLibrary()
}
function fmtRecMs(ms) {
  const s = Math.floor((ms || 0) / 1000)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

const CLUSTER_RULES = [
  ['Reports and tests', ['report', 'blood', 'urine', 'test', 'mri', 'scan', 'रिपोर्ट', 'ब्लड', 'यूरिन']],
  ['Hormones', ['testosterone', 'thyroid', 'hormone', 'हार्मोन']],
  ['Pain', ['pain', 'दर्द', 'back', 'कमर', 'knee', 'घुटन', 'neck', 'sciatica', 'slip']],
  ['Stones and urine', ['stone', 'पथरी', 'peshab', 'पेशाब', 'kidney', 'किडनी']],
  ['Greetings', ['diwali', 'deepawali', 'christmas', 'eid', 'नवरात्र']],
  ['Diet and daily care', ['diet', 'खाने', 'exercise', 'कसरत', 'walk', 'वजन']],
]
const TYPE_RULES = [
  ['Comparison explainer', ['vs', 'versus', 'difference', 'तुलना', 'फर्क', 'या']],
  ['Diagnosis / report explanation', ['report', 'blood', 'urine', 'mri', 'रिपोर्ट', 'scan']],
  ['Myth buster', ['myth', 'गलत', 'सच']],
  ['Single exercise / home care tip', ['exercise', 'कसरत', 'home', 'टिप']],
  ['Seasonal health alert', ['diwali', 'deepawali', 'season', 'गर्मी', 'सर्दी']],
  ['FAQ', ['क्यों', 'why', 'क्या']],
  ['When-to-worry symptom', ['worry', 'खतरा', 'कब']],
  ['Lifestyle / diet / exercise', ['diet', 'खाने', 'वजन', 'walk']],
]
const EXTRA_TYPES = ['Comparison explainer', 'FAQ', 'Myth buster', 'Lifestyle / diet / exercise', 'Diagnosis / report explanation', 'Single exercise / home care tip']
const OPENINGS = ['Question', 'Direct statement', 'Myth']

const fmt = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}K` : `${n}`)
const eng = (p) => (p.views ? (((p.likes || 0) + (p.comments || 0) + (p.shares || 0) + (p.saves || 0)) / p.views) * 100 : 0)
const sum = (a) => a.reduce((x, y) => x + y, 0)
const med = (a) => {
  const s = [...a].sort((x, y) => x - y)
  const m = s.length >> 1
  return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : 0
}
function reelText(reel) { return `${reel.caption || ''} ${reel.title || ''}`.toLowerCase() }
function clustersFrom(reels) {
  const buckets = new Map()
  reels.forEach((reel) => {
    const text = reelText(reel)
    const hit = CLUSTER_RULES.find(([, keys]) => keys.some((k) => text.includes(k)))
    const name = hit ? hit[0] : ((reel.caption || reel.title || 'Untitled').replace(/\s+/g, ' ').trim().split(' ').slice(0, 5).join(' ') || 'Untitled')
    if (!buckets.has(name)) buckets.set(name, [])
    buckets.get(name).push(reel)
  })
  return [...buckets.entries()].map(([name, items]) => ({
    name,
    items,
    reach: med(items.map((r) => Number(r.reach) || 0)),
    views: sum(items.map((r) => Number(r.views) || 0)),
  })).sort((a, b) => b.reach - a.reach || b.items.length - a.items.length).slice(0, 8)
}
function viewsOf(items) { return sum(items.map((r) => Number(r.views) || 0)) }
function typesFrom(reels) {
  const scored = TYPE_RULES.map(([name, keys]) => {
    const items = reels.filter((r) => keys.some((k) => reelText(r).includes(k)))
    return { name, views: viewsOf(items), seen: items.length > 0 }
  }).filter((row) => row.seen).sort((a, b) => b.views - a.views)
  const extra = EXTRA_TYPES.filter((name) => !scored.some((row) => row.name === name)).slice(0, Math.max(0, 3 - scored.length))
  return [...scored, ...extra.map((name) => ({ name, views: 0, seen: false }))]
}
function openingsFrom(reels) {
  const isQ = (r) => /[?？]/.test(`${r.caption || ''} ${r.title || ''}`)
  const isMyth = (r) => /myth|गलत|सच/.test(reelText(r))
  const groups = [
    ['Question', reels.filter(isQ)],
    ['Myth', reels.filter(isMyth)],
    ['Direct statement', reels.filter((r) => reelText(r) && !isQ(r) && !isMyth(r))],
  ]
  const scored = groups.filter(([, items]) => items.length).map(([name, items]) => ({ name, views: viewsOf(items), seen: true }))
  const extra = OPENINGS.filter((name) => !scored.some((row) => row.name === name))
  return [...scored.sort((a, b) => b.views - a.views), ...extra.map((name) => ({ name, views: 0, seen: false }))]
}
function spoken(text) {
  return String(text || '').replace(/^\s*\*?\s*\[[^\]]+\]\s*[A-Za-z /-]*\*?\s*/gm, '').trim()
}
const SECTION_FALLBACK = ['HOOK', 'INTRODUCTION', 'EXPLANATION', 'CTA']
function normalizeSectionName(name) {
  const n = String(name || '').trim().toUpperCase().replace(/[_-]+/g, ' ')
  if (/HOOK|HOOKS/.test(n)) return 'HOOK'
  if (/INTRO/.test(n)) return 'INTRODUCTION'
  if (/EXPLAIN|REASON|ANSWER|BODY|MIDDLE|CORE/.test(n)) return 'EXPLANATION'
  if (/CTA|CLOSE|ENDING|ACTION|CALL/.test(n)) return 'CTA'
  return n || 'SECTION'
}
function sectionsFrom(text) {
  const raw = String(text || '').replace(/\u2013|\u2014/g, '-').trim()
  if (!raw) return []
  const re = /(?:^|\n)\s*\*?\s*\[([^\]]+)\]\s*([A-Za-z][A-Za-z /-]*)\*?\s*(?=\n|$)/g
  const matches = [...raw.matchAll(re)]
  if (matches.length >= 2) {
    return matches.map((m, i) => {
      const start = m.index + m[0].length
      const end = i + 1 < matches.length ? matches[i + 1].index : raw.length
      const timing = m[1].trim()
      const name = normalizeSectionName(m[2])
      const body = raw.slice(start, end).replace(/^\*+\s*|\s*\*+$/g, '').trim()
      const timed = /\d/.test(timing) || /s$/i.test(timing)
      return { id: timed ? `[${timing}] ${name}` : name, text: body }
    }).filter((s) => s.text)
  }
  let parts = raw.split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean)
  if (parts.length < 2) {
    const sentences = raw.split(/(?<=[।.!?])\s+/).map((s) => s.trim()).filter(Boolean)
    if (sentences.length >= 4) {
      const size = Math.ceil(sentences.length / 4)
      parts = [0, 1, 2, 3].map((i) => sentences.slice(i * size, i === 3 ? undefined : (i + 1) * size).join(' ')).filter(Boolean)
    } else if (raw) parts = [raw]
  }
  return parts.map((body, i) => {
    const cleaned = body.replace(/^\*?\s*\[[^\]]+\]\s*[A-Za-z /-]*\*?\s*/i, '').trim() || body
    const label = SECTION_FALLBACK[Math.min(i, SECTION_FALLBACK.length - 1)]
    const id = parts.length === 1 ? 'SCRIPT' : (i === parts.length - 1 ? 'CTA' : label)
    return { id, text: cleaned }
  })
}
function isGreetingOrStatic(r) {
  const t = reelText(r)
  const greet = CLUSTER_RULES.find(([n]) => n === 'Greetings')
  if (greet?.[1]?.some((k) => t.includes(k))) return true
  if (/happy |wishes|greeting|festival|may this|शुभ|मुबारक|दीपावली|दिवाली/.test(t)) return true
  const mt = String(r.media_type || '').toUpperCase()
  const mp = String(r.media_product_type || '').toUpperCase()
  if (mt === 'IMAGE' || mt === 'CAROUSEL_ALBUM') return true
  if (mp === 'FEED' || mp === 'POST' || mp === 'CAROUSEL_ALBUM') return true
  return false
}
function evidenceOf(items) {
  return (items || []).slice(0, 6).map((r) => ({
    caption: (r.caption || r.title || '').slice(0, 180),
    views: r.views || 0,
    reach: r.reach || 0,
  }))
}
function reelKey(r) {
  return String(r.id || r.media_id || r.permalink || r.caption || r.title || '')
}

function livePosts() { return DATA.posts.filter((p) => !bag.dropped.includes(p.id)) }
function postBy(id) { return DATA.posts.find((p) => p.id === id) }
function topicRows() {
  const L = livePosts()
  const cm = {}
  ;['Instagram', 'YouTube'].forEach((c) => { cm[c] = med(L.filter((p) => p.ch === c).map((p) => p.views)) || 1 })
  return DATA.profile.topics.map((o) => {
    const a = L.filter((p) => p.topic === o.n)
    return { n: o.n, a, x: a.length ? sum(a.map((p) => p.views / cm[p.ch])) / a.length : 0, e: a.length ? sum(a.map(eng)) / a.length : 0 }
  })
}

export default function ClientContent({ view = 'new' }) {
  const [, bump] = useState(0)
  const { clientId } = useParams()
  const { token, user } = useAuth()
  const recRef = useRef(null)
  const [posts, setPosts] = useState(null)
  const [hydrated, setHydrated] = useState(false)
  const redraw = (opts = {}) => {
    if (!opts.skipPersist) {
      const pending = persistLibrary()
      pending.then((ok) => {
        if (ok === false && !opts.quiet) {
          bag.chat = [...(bag.chat || []).slice(-30), { r: 'a', t: 'Could not save draft to this browser (storage full or blocked).' }]
          bump((n) => n + 1)
        }
      })
    }
    bump((n) => n + 1)
  }
  bumpRelay = () => bump((n) => n + 1)
  const who = (user?.clients || []).find((c) => c.id === clientId || c.client_id === clientId)?.name || posts?.handle || 'Your account'

  useLayoutEffect(() => {
    if (view !== 'new' || !clientId) return
    let cancelled = false
    const loadGen = (library._loadGen = (library._loadGen || 0) + 1)
    setHydrated(false)
    ;(async () => {
      const ok = await loadLibrary(clientId, loadGen)
      if (cancelled || !ok || library._loadGen !== loadGen) return
      setHydrated(true)
      bump((n) => n + 1)
    })()
    return () => {
      cancelled = true
      if (library.ready && library._loadGen === loadGen) persistLibrary()
    }
  }, [view, clientId])

  useEffect(() => {
    if (view !== 'new' || !clientId || !hydrated) return
    const onHide = () => { if (library.ready) persistLibrary() }
    const onVis = () => { if (document.visibilityState === 'hidden' && library.ready) persistLibrary() }
    window.addEventListener('beforeunload', onHide)
    document.addEventListener('visibilitychange', onVis)
    const pulse = setInterval(() => { if (library.ready) persistLibrary() }, 8000)
    return () => {
      if (library.ready) persistLibrary()
      window.removeEventListener('beforeunload', onHide)
      document.removeEventListener('visibilitychange', onVis)
      clearInterval(pulse)
    }
  }, [view, clientId, hydrated])

  useEffect(() => {
    if (view !== 'new' || !token || !clientId) return
    let stop = false
    const until = new Date()
    const since = new Date()
    since.setDate(since.getDate() - 90)
    const iso = (d) => d.toISOString().slice(0, 10)
    api.instagramAnalytics(token, clientId, { since: iso(since), until: iso(until) })
      .then((data) => { if (!stop) setPosts({ reels: data.reels || [], handle: data.instagram || '' }) })
      .catch(() => { if (!stop) setPosts({ reels: [], handle: '', error: 'Could not read posts.' }) })
    // Prefetch Meta connection flags so Publish shows Connected without a fake Connect click.
    Promise.all([
      api.getInstagramConfig(token, clientId).catch(() => null),
      api.getFacebookConfig(token, clientId).catch(() => null),
    ]).then(([ig, fb]) => {
      if (stop) return
      const igConn = ig?.connection || {}
      const fbConn = fb?.connection || {}
      const igOk = !!(igConn.connected || igConn.instagram_user_id)
      const fbOk = !!(fbConn.connected && fbConn.selected_page_id)
      bag.conn = {
        ...bag.conn,
        Instagram: igOk,
        Facebook: fbOk,
        YouTube: false,
        InstagramUsername: igConn.instagram_username || '',
        FacebookPage: fbConn.selected_page_name || '',
      }
      if (igOk) {
        bag.pub = bag.pub || {}
        bag.pub.ch = { ...(bag.pub.ch || {}), Instagram: true }
      }
      bump((n) => n + 1)
    })
    return () => { stop = true }
  }, [view, token, clientId])

  useEffect(() => () => {
    if (recTimer) clearInterval(recTimer)
  }, [])

  async function rec() {
    if (bag.rec && recRef.current) {
      recRef.current.stop()
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mr = new MediaRecorder(stream)
      const chunks = []
      recRef.current = mr
      mr.ondataavailable = (e) => { if (e.data?.size) chunks.push(e.data) }
      mr.onstop = () => {
        stream.getTracks().forEach((track) => track.stop())
        if (recTimer) { clearInterval(recTimer); recTimer = null }
        bag.rec = false
        const blob = new Blob(chunks, { type: mr.mimeType || 'audio/webm' })
        const reader = new FileReader()
        reader.onloadend = () => {
          bag.voice = typeof reader.result === 'string' ? reader.result : URL.createObjectURL(blob)
          bag.recMs = 0
          bag.chat.push({ r: 'a', t: 'Voice take saved. You can redo or continue.' })
          redraw()
        }
        reader.onerror = () => {
          bag.voice = URL.createObjectURL(blob)
          bag.recMs = 0
          redraw()
        }
        reader.readAsDataURL(blob)
      }
      mr.start()
      bag.rec = true
      bag.recMs = 0
      bag.voice = null
      bag.step = 2
      bag.max = Math.max(bag.max || 0, 2)
      bag.chat.push({ r: 'a', t: 'Recording — read the script out loud. Hit Stop when done.' })
      persistLibrary()
      if (recTimer) clearInterval(recTimer)
      recTimer = setInterval(() => {
        bag.recMs = (bag.recMs || 0) + 250
        redraw({ skipPersist: true })
      }, 250)
      redraw()
    } catch {
      bag.chat.push({ r: 'a', t: 'The microphone is blocked. Allow it, or upload an audio file.' })
      redraw()
    }
  }
  function move(list, from, to) {
    if (from === to || from < 0 || to < 0) return
    const [item] = list.splice(from, 1)
    list.splice(to, 0, item)
    redraw()
  }
  function syncScript(sections) {
    bag.sections = sections
    bag.script = sections.map((s) => s.text)
    bag.max = Math.max(bag.max, 1)
  }
  function sparksPayload(reelsList) {
    const hits = (reelsList || [])
      .filter((r) => bag.sparks.hitIds.includes(reelKey(r)))
      .map((r) => ({ caption: (r.caption || r.title || '').slice(0, 180), views: r.views || 0 }))
    return {
      seed: (bag.sparks.seed || '').trim(),
      audience: (bag.sparks.audience || '').trim(),
      themes: [...bag.sparks.themes],
      hits,
    }
  }
  function sparksReady() {
    const s = bag.sparks
    return !!(s.seed.trim() || s.audience.trim() || s.hitIds.length || s.themes.length)
  }
  function phaseIndex(id) {
    return IDEATE_PHASES.findIndex(([k]) => k === id)
  }
  function canVisitPhase(id) {
    if (id === 'sparks') return true
    if (id === 'board') return bag.board.some((a) => !a.killed) || bag.ideatePhase === 'board'
    if (id === 'shortlist') return bag.shortlist.length > 0
    if (id === 'commit') return !!bag.committed
    return false
  }
  function goIdeatePhase(id) {
    if (!canVisitPhase(id)) return
    bag.ideatePhase = id
    redraw()
  }
  async function runBrainstorm(note, { fromId } = {}) {
    const isRemix = !!(note && (fromId || bag.board.length))
    if (bag.busy) return
    if (!isRemix && !sparksReady()) return
    bag.busy = isRemix ? 'remix' : 'brainstorm'
    bag.remixFrom = fromId || ''
    bag.chat.push({
      r: 'a',
      t: isRemix
        ? 'Remixing — new angles will appear on the board. Wait until this finishes.'
        : 'Brainstorming a board of angles from your sparks. Wait until this finishes.',
    })
    redraw()
    const reelsList = posts?.reels || []
    try {
      const out = await api.brainstormPiece(token, clientId, {
        sparks: sparksPayload(reelsList),
        evidence: evidenceOf(reelsList),
        note: note || '',
        language: bag.sparks.language || 'english',
      })
      const fresh = (out.angles || []).filter((a) => a?.text).map((a) => ({
        id: nextIdeaId(),
        text: a.text,
        source: a.source || 'mix',
        why: a.why || '',
        pinned: false,
        killed: false,
        fresh: true,
      }))
      if (isRemix && bag.board.length) {
        bag.board = [
          ...bag.board.filter((a) => !a.killed).map((a) => ({ ...a, fresh: false })),
          ...fresh,
        ]
      } else {
        bag.board = fresh
        bag.shortlist = []
        bag.committed = null
        bag.ideas = []
        bag.suggestion = null
      }
      bag.ideatePhase = 'board'
      bag.chat.push({
        r: 'a',
        t: isRemix
          ? `Added ${fresh.length} remixed angles (highlighted). Pin keepers or Drop the rest.`
          : `${fresh.length} angles on the board. Pin keepers, Drop the rest, then shortlist.`,
      })
    } catch (err) {
      bag.chat.push({ r: 'a', t: err?.message || 'Could not brainstorm.' })
    }
    bag.busy = ''
    bag.remixFrom = ''
    redraw()
  }
  function pinAngle(id) {
    if (bag.busy) return
    const a = bag.board.find((x) => x.id === id)
    if (!a || a.killed) return
    a.pinned = !a.pinned
    redraw()
  }
  function dropAngle(id) {
    if (bag.busy) return
    const a = bag.board.find((x) => x.id === id)
    if (!a) return
    a.killed = true
    a.pinned = false
    bag.bank.push({ ...a })
    bag.shortlist = bag.shortlist.filter((x) => x.id !== id)
    if (bag.committed?.id === id) bag.committed = null
    redraw()
  }
  function addOwnAngle(text) {
    const t = text.trim()
    if (!t) return
    bag.board.unshift({
      id: nextIdeaId(), text: t, source: 'seed', why: 'Your idea.', pinned: true, killed: false,
    })
    bag.ideatePhase = 'board'
    redraw()
  }
  function buildShortlist() {
    const pinned = bag.board.filter((a) => a.pinned && !a.killed)
    if (!pinned.length) {
      bag.chat.push({ r: 'a', t: 'Pin at least one angle before shortlisting.' })
      redraw()
      return
    }
    bag.shortlist = pinned.slice(0, 5).map((a) => ({ ...a }))
    bag.ideatePhase = 'shortlist'
    bag.chat.push({ r: 'a', t: `${bag.shortlist.length} on the shortlist. Pick one to commit, then lock format.` })
    redraw()
  }
  function commitAngle(idea) {
    bag.committed = { ...idea }
    bag.cluster = idea.text.slice(0, 80)
    bag.ideatePhase = 'commit'
    bag.ideas = []
    bag.suggestion = null
    bag.chat.push({ r: 'a', t: 'Idea locked. Choose type, opening, and length — then generate lines.' })
    redraw()
  }
  async function generateSuggestion(note) {
    if (!bag.committed?.text || !bag.videoType || !bag.opening || bag.busy) return
    bag.busy = 'suggest'
    bag.chat.push({ r: 'a', t: note ? 'Rewriting that option. Wait until this finishes.' : 'Writing 3 or 4 options. Wait until this finishes.' })
    redraw()
    try {
      const out = await api.suggestPiece(token, clientId, {
        cluster: bag.committed.text,
        videoType: bag.videoType,
        format: bag.length,
        opening: bag.opening,
        evidence: evidenceOf(posts?.reels || []),
        note: note || `Committed idea: ${bag.committed.text}. Why: ${bag.committed.why || ''}`,
        language: bag.sparks.language || 'english',
      })
      const ideas = (out.suggestions || []).filter((row) => row?.line).slice(0, 4)
      bag.ideas = ideas
      bag.pick = 0
      bag.suggestion = ideas[0] || null
      bag.focus = ideas.length ? '0-line' : ''
      bag.chat.push({ r: 'a', t: `${ideas.length} options. Choose one card with “Use this”, then generate the script.` })
    } catch (err) {
      bag.chat.push({ r: 'a', t: err?.message || 'Could not write a suggestion.' })
    }
    bag.busy = ''
    redraw()
  }
  function pickIdea(i) {
    const idea = bag.ideas[i]
    if (!idea) return
    bag.pick = i
    bag.suggestion = idea
    bag.focus = `${i}-line`
    redraw()
  }
  async function generateScript() {
    if (!bag.suggestion?.line || bag.busy) return
    bag.busy = 'script'
    bag.step = 1
    bag.max = Math.max(bag.max || 0, 1)
    bag.chat.push({ r: 'a', t: 'Writing the script.' })
    redraw({ skipPersist: true })
    await persistLibrary()
    try {
      const out = await api.scriptPiece(token, clientId, {
        cluster: bag.cluster || bag.committed?.text || '',
        videoType: bag.videoType,
        format: bag.length,
        opening: bag.opening,
        line: bag.suggestion.line,
        points: bag.suggestion.points,
        language: bag.sparks.language || 'english',
      })
      syncScript(sectionsFrom(out.script))
      bag.focus = bag.sections[0]?.id || ''
      bag.chat.push({ r: 'a', t: 'Script is in. Click a paragraph, then tell me what to change.' })
    } catch (err) {
      bag.chat.push({ r: 'a', t: err?.message || 'Could not write the script.' })
    }
    bag.busy = ''
    bump((n) => n + 1)
    await persistLibrary()
  }
  async function say(raw) {
    const t = raw.trim()
    if (!t || bag.busy) return
    bag.chat.push({ r: 'u', t })
    redraw()
    if (bag.step === 1 && bag.sections.length && bag.focus) {
      bag.busy = 'refine'
      redraw()
      try {
        const out = await api.refinePiece(token, clientId, {
          script: bag.sections.map((s) => s.text).join('\n\n'),
          section: bag.focus,
          userPrompt: t,
          videoType: bag.videoType,
          format: bag.length,
          cluster: bag.cluster,
          line: bag.suggestion?.line || '',
          language: bag.sparks.language || 'english',
        })
        syncScript(sectionsFrom(out.script))
        bag.chat.push({ r: 'a', t: `Updated ${bag.focus}.` })
      } catch (err) {
        bag.chat.push({ r: 'a', t: err?.message || 'Could not change that paragraph.' })
      }
      bag.busy = ''
      redraw()
      return
    }
    if (bag.ideatePhase === 'board' && bag.step === 0) {
      await runBrainstorm(`Add more angles related to: ${t}`, {})
      return
    }
    if (bag.ideas?.length && bag.focus) {
      const match = String(bag.focus).match(/^(\d+)-(line|point \d+)$/)
      const n = match ? Number(match[1]) + 1 : bag.pick + 1
      const part = match ? match[2] : 'line'
      const current = bag.ideas.map((idea, i) => `${i + 1}. ${idea.line}`).join(' | ')
      const note = `Current suggestions: ${current}. Change only suggestion ${n}, its ${part}. Request: ${t}`
      await generateSuggestion(note)
      return
    }
    bag.chat.push({ r: 'a', t: 'Follow Sparks → Board → Shortlist → Commit. On Commit, generate lines, then click a line to change it here.' })
    redraw()
  }

  const reels = posts?.reels || []
  const clusters = clustersFrom(reels)
  const hitCandidates = [...reels]
    .filter((r) => !isGreetingOrStatic(r))
    .sort((a, b) => (Number(b.views) || 0) - (Number(a.views) || 0))
    .slice(0, 8)
  const types = typesFrom(reels)
  const openings = openingsFrom(reels)
  const commitReady = !!(bag.committed?.text && bag.videoType && bag.opening)

  if (view === 'perf') {
    return (
      <InstagramAnalyticsDashboard
        showDisconnect={false}
        fetchAnalytics={(range) => api.instagramAnalytics(token, clientId, range)}
        fetchInsights={(range) => api.instagramAnalyticsInsights(token, clientId, range)}
      />
    )
  }

  if (!hydrated) {
    return (
      <div className="pv">
        <div className="mut">Videos · restoring drafts…</div>
        <h1>{who}</h1>
        <div className="slot">Loading your video drafts…</div>
      </div>
    )
  }

  return (
    <div className="pv">
      <div className="mut">
        Videos · stage {bag.step + 1}/{STEPS.length}
        {library.savedAt ? ` · saved ${new Date(library.savedAt).toLocaleTimeString()}` : ' · saving…'}
        {library.savedOk === false ? ' · save failed — check browser storage' : ''}
      </div>
      <div className="row" style={{ alignItems: 'flex-end', marginBottom: 10 }}>
        <h1 className="g" style={{ margin: 0 }}>{who}</h1>
        <button type="button" className="btn pri" onClick={() => createPiece(redraw)}>+ New video</button>
      </div>
      <div className="video-switcher" role="tablist" aria-label="Video drafts">
        {library.pieces.map((p) => {
          const on = p.id === library.activeId
          const stage = STEPS[Math.min(p.step || 0, STEPS.length - 1)]?.[0] || 'Ideate'
          const n = Math.min((p.step || 0) + 1, STEPS.length)
          return (
            <div key={p.id} className={`video-tab${on ? ' on' : ''}`}>
              <button type="button" role="tab" aria-selected={on} className="video-tab-main" onClick={() => selectPiece(p.id, redraw)}>
                <em>{n}/{STEPS.length} {stage}</em>
                <b>{pieceTitle(p)}</b>
              </button>
            </div>
          )
        })}
      </div>
      <div className="steps">
        {STEPS.map((s, i) => (
          <button key={s[0]} type="button" className={i === bag.step ? 'cur' : i < bag.step ? 'done' : ''} disabled={i > bag.max} onClick={() => goStep(i, redraw)}>
            <b>{i + 1}. {s[0]}</b><span>{s[1]}</span>
          </button>
        ))}
      </div>
      {bag.step === 0 && (
        <div className="cols">
          <div>
            <div className="ideate-phases" role="tablist" aria-label="Ideate steps">
              {IDEATE_PHASES.map(([id, label, hint], i) => {
                const cur = phaseIndex(bag.ideatePhase)
                const done = i < cur
                const on = id === bag.ideatePhase
                return (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={on}
                    className={on ? 'on' : done ? 'done' : ''}
                    disabled={!canVisitPhase(id)}
                    onClick={() => goIdeatePhase(id)}
                  >
                    <b>{i + 1}. {label}</b>
                    <span>{hint}</span>
                  </button>
                )
              })}
            </div>

            {bag.ideatePhase === 'sparks' && (
              <div className="box w">
                <div className="row">
                  <div className="g">
                    <h3>Sparks</h3>
                    <div className="mut">Gather fuel first. You need at least one spark — then brainstorm.</div>
                  </div>
                  <span className="mut">{posts ? `${reels.length} reels · 90d` : 'Reading posts…'}</span>
                </div>
                {posts?.error ? <p className="mut">{posts.error}</p> : null}
                <div className="lab">Language</div>
                <div className="chip-wrap">
                  {LANG_OPTIONS.map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      className={`chip${bag.sparks.language === id ? ' on' : ''}`}
                      onClick={() => { bag.sparks.language = id; redraw() }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <p className="mut" style={{ marginTop: 0 }}>Ideas and lines will be written in this language (not guessed from old captions).</p>
                <div className="spark-grid">
                  <div className="spark-card">
                    <div className="lab">From you</div>
                    <textarea
                      placeholder="I want to talk about…"
                      value={bag.sparks.seed}
                      onChange={(e) => { bag.sparks.seed = e.target.value; redraw() }}
                    />
                  </div>
                  <div className="spark-card">
                    <div className="lab">Audience</div>
                    <textarea
                      placeholder="Questions, comments, DMs, myths you keep hearing…"
                      value={bag.sparks.audience}
                      onChange={(e) => { bag.sparks.audience = e.target.value; redraw() }}
                    />
                  </div>
                  <div className="spark-card">
                    <div className="lab">From your hits</div>
                    {!posts ? <div className="mut">Loading…</div> : hitCandidates.length ? (
                      <div className="spark-hits">
                        {hitCandidates.map((r) => {
                          const id = reelKey(r)
                          const on = bag.sparks.hitIds.includes(id)
                          const title = (r.caption || r.title || 'Untitled').replace(/\s+/g, ' ').trim()
                          return (
                            <button
                              key={id || title}
                              type="button"
                              className={`hit-chip${on ? ' on' : ''}`}
                              onClick={() => {
                                bag.sparks.hitIds = on
                                  ? bag.sparks.hitIds.filter((x) => x !== id)
                                  : [...bag.sparks.hitIds, id]
                                redraw()
                              }}
                            >
                              <strong>{fmt(Number(r.views) || 0)}</strong>
                              <span>{title.slice(0, 72)}{title.length > 72 ? '…' : ''}</span>
                            </button>
                          )
                        })}
                      </div>
                    ) : <p className="mut">No reels yet — use your own idea or audience notes.</p>}
                  </div>
                  <div className="spark-card">
                    <div className="lab">Themes from posts</div>
                    {clusters.filter((c) => c.name !== 'Greetings').length ? (
                      <div className="chip-wrap">
                        {clusters.filter((c) => c.name !== 'Greetings').map((c) => {
                          const on = bag.sparks.themes.includes(c.name)
                          return (
                            <button
                              key={c.name}
                              type="button"
                              className={`chip${on ? ' on' : ''}`}
                              onClick={() => {
                                bag.sparks.themes = on
                                  ? bag.sparks.themes.filter((t) => t !== c.name)
                                  : [...bag.sparks.themes, c.name]
                                redraw()
                              }}
                            >
                              {c.name}
                            </button>
                          )
                        })}
                      </div>
                    ) : <p className="mut">{posts ? 'No theme cues yet — sparks above still work.' : 'Loading…'}</p>}
                  </div>
                </div>
                <div className="nav">
                  <span className="mut">{sparksReady() ? 'Ready to diverge.' : 'Add at least one spark.'}</span>
                  <button type="button" className="btn pri" disabled={!sparksReady() || bag.busy === 'brainstorm'} onClick={() => runBrainstorm('')}>
                    {bag.busy === 'brainstorm' ? 'Brainstorming…' : 'Brainstorm board'}
                  </button>
                </div>
              </div>
            )}

            {bag.ideatePhase === 'board' && (
              <div className={`box w${bag.busy === 'remix' || bag.busy === 'brainstorm' ? ' is-waiting' : ''}`}>
                <div className="row">
                  <div className="g">
                    <h3>Board</h3>
                    <div className="mut">Diverge — pin keepers, Drop the rest. No format yet.</div>
                  </div>
                  <div className="row">
                    <button type="button" className="btn" disabled={!!bag.busy} onClick={() => goIdeatePhase('sparks')}>Edit sparks</button>
                    <button type="button" className="btn" disabled={!!bag.busy} onClick={() => runBrainstorm('Generate more different angles from the same sparks.')}>
                      {bag.busy === 'brainstorm' ? 'Working…' : 'More'}
                    </button>
                  </div>
                </div>
                {(bag.busy === 'remix' || bag.busy === 'brainstorm') && (
                  <div className="wait-banner" role="status" aria-live="polite">
                    <span className="pulse" aria-hidden />
                    <div>
                      <b>{bag.busy === 'remix' ? 'Remixing — please wait' : 'Brainstorming — please wait'}</b>
                      <div className="mut">
                        {bag.busy === 'remix'
                          ? 'New angles will appear on this board when ready. Pin / Drop / Remix are paused.'
                          : 'Building your board. Actions are paused until this finishes.'}
                      </div>
                    </div>
                  </div>
                )}
                <OwnAngle onAdd={addOwnAngle} disabled={!!bag.busy} />
                {bag.busy === 'brainstorm' && !bag.board.length ? <div className="slot">Dumping angles onto the board…</div> : null}
                <div className={`board-grid${bag.busy ? ' dimmed' : ''}`}>
                  {bag.board.filter((a) => !a.killed).map((a) => (
                    <div key={a.id} className={`angle${a.pinned ? ' pinned' : ''}${a.fresh ? ' is-fresh' : ''}${bag.remixFrom === a.id ? ' is-remixing' : ''}`}>
                      <div className="angle-top">
                        <span className={`src src-${a.source}`}>{a.source}</span>
                        <div className="angle-acts">
                          <button type="button" className="btn" disabled={!!bag.busy} onClick={() => pinAngle(a.id)}>{a.pinned ? 'Pinned' : 'Pin'}</button>
                          <button type="button" className="btn" disabled={!!bag.busy} onClick={() => dropAngle(a.id)}>Drop</button>
                          <button
                            type="button"
                            className="btn"
                            disabled={!!bag.busy}
                            onClick={() => runBrainstorm(
                              `SCAMPER remix of this angle into 3–4 new ones (zoom in, flip/myth, combine, reverse). Keep originals separate. Angle: ${a.text}`,
                              { fromId: a.id },
                            )}
                          >
                            {bag.remixFrom === a.id ? 'Remixing…' : 'Remix'}
                          </button>
                        </div>
                      </div>
                      {bag.remixFrom === a.id ? <p className="mut remix-note">Remixing this card — wait for new angles…</p> : null}
                      <p className="angle-text">{a.text}</p>
                      {a.why ? <p className="mut">{a.why}</p> : null}
                    </div>
                  ))}
                </div>
                {!bag.board.filter((a) => !a.killed).length && bag.busy !== 'brainstorm' ? (
                  <div className="slot">No angles yet. Go back to Sparks and brainstorm.</div>
                ) : null}
                <div className="nav">
                  <span className="mut">{bag.board.filter((a) => a.pinned && !a.killed).length} pinned</span>
                  <button type="button" className="btn pri" disabled={!!bag.busy || !bag.board.some((a) => a.pinned && !a.killed)} onClick={buildShortlist}>
                    Shortlist pinned
                  </button>
                </div>
              </div>
            )}

            {bag.ideatePhase === 'shortlist' && (
              <div className="box w">
                <div className="row">
                  <div className="g">
                    <h3>Shortlist</h3>
                    <div className="mut">Converge — keep a few, pick one to commit.</div>
                  </div>
                  <button type="button" className="btn" onClick={() => goIdeatePhase('board')}>Back to board</button>
                </div>
                {bag.shortlist.length ? (
                  <div className="board-grid">
                    {bag.shortlist.map((a) => (
                      <div key={a.id} className={`angle short${bag.committed?.id === a.id ? ' pinned' : ''}`}>
                        <span className={`src src-${a.source}`}>{a.source}</span>
                        <p className="angle-text">{a.text}</p>
                        <label className="mut">Why this one</label>
                        <input
                          value={a.why || ''}
                          onChange={(e) => {
                            a.why = e.target.value
                            const board = bag.board.find((x) => x.id === a.id)
                            if (board) board.why = e.target.value
                            redraw()
                          }}
                        />
                        <div className="nav" style={{ marginTop: 10 }}>
                          <span />
                          <button type="button" className="btn pri" onClick={() => commitAngle(a)}>Commit to this</button>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : <div className="slot">Pin angles on the board, then shortlist.</div>}
              </div>
            )}

            {bag.ideatePhase === 'commit' && (
              <>
                <div className="box w">
                  <div className="row">
                    <div className="g">
                      <h3>Commit</h3>
                      <div className="mut">Idea is locked. Now choose format — then generate lines.</div>
                    </div>
                    <button type="button" className="btn" onClick={() => goIdeatePhase('shortlist')}>Change idea</button>
                  </div>
                  {bag.committed ? (
                    <div className="committed">
                      <div className="lab">Chosen idea</div>
                      <p className="angle-text">{bag.committed.text}</p>
                      {bag.committed.why ? <p className="mut">{bag.committed.why}</p> : null}
                    </div>
                  ) : <div className="slot">Pick an idea from the shortlist first.</div>}
                  <div className="lab">Reel type</div>
                  <div className="chip-wrap">
                    {(types.length ? types : EXTRA_TYPES.map((name) => ({ name }))).map((row) => (
                      <button key={row.name} type="button" className={`chip${bag.videoType === row.name ? ' on' : ''}`} onClick={() => { bag.videoType = row.name; bag.ideas = []; bag.suggestion = null; redraw() }}>{row.name}</button>
                    ))}
                  </div>
                  <div className="lab">Opening</div>
                  <div className="chip-wrap">
                    {(openings.length ? openings : OPENINGS.map((name) => ({ name }))).map((row) => (
                      <button key={row.name} type="button" className={`chip${bag.opening === row.name ? ' on' : ''}`} onClick={() => { bag.opening = row.name; bag.ideas = []; bag.suggestion = null; redraw() }}>{row.name}</button>
                    ))}
                  </div>
                  <div className="lab">Length</div>
                  <div className="chip-wrap">
                    {['Short', 'Long'].map((name) => (
                      <button key={name} type="button" className={`chip${bag.length === name ? ' on' : ''}`} onClick={() => { bag.length = name; redraw() }}>{name}</button>
                    ))}
                  </div>
                  <div className="nav">
                    <span className="mut">{commitReady ? 'Ready to write lines.' : 'Pick type and opening.'}</span>
                    <button type="button" className="btn pri" disabled={!commitReady || bag.busy === 'suggest'} onClick={() => generateSuggestion('')}>
                      {bag.busy === 'suggest' ? 'Writing…' : 'Generate lines'}
                    </button>
                  </div>
                </div>
                <div className={`box${bag.busy === 'suggest' ? ' is-waiting' : ''}`}>
                  <div className="row">
                    <div className="g">
                      <h3>Pick one option</h3>
                      <div className="mut">Press <b>Use this</b> on a card, then generate the script from the bar below.</div>
                    </div>
                  </div>
                  {bag.suggestion?.line ? (
                    <div className="script-bar">
                      <div>
                        <b>Option {bag.pick + 1} selected</b>
                        <div className="mut">{bag.suggestion.line.slice(0, 90)}{bag.suggestion.line.length > 90 ? '…' : ''}</div>
                      </div>
                      <button type="button" className="btn pri" disabled={!!bag.busy} onClick={generateScript}>
                        {bag.busy === 'script' ? 'Writing script…' : 'Generate script'}
                      </button>
                    </div>
                  ) : bag.ideas?.length ? (
                    <p className="mut">Select a card to unlock Generate script.</p>
                  ) : null}
                  {bag.busy === 'suggest' ? (
                    <div className="wait-banner" role="status" aria-live="polite">
                      <span className="pulse" aria-hidden />
                      <div>
                        <b>Writing options — please wait</b>
                        <div className="mut">Cards will appear here when ready.</div>
                      </div>
                    </div>
                  ) : null}
                  {bag.ideas?.length ? (
                    bag.ideas.map((idea, i) => {
                      const on = bag.pick === i && bag.suggestion?.line === idea.line
                      return (
                        <div key={`${i}-${idea.line}`} className={`idea-card${on ? ' on' : ''}`}>
                          <div className="idea-card-head">
                            <span className="lab">Option {i + 1}</span>
                            {on ? <span className="picked-tag">Selected</span> : null}
                          </div>
                          <p className="angle-text">{idea.line}</p>
                          <div className="lab">What it covers</div>
                          <ol className="pts quiet">
                            {(idea.points || []).map((p, j) => (
                              <li key={`${j}-${p}`}>{p}</li>
                            ))}
                          </ol>
                          <div className="idea-card-foot">
                            <button type="button" className={`btn${on ? '' : ' pri'}`} onClick={() => pickIdea(i)}>
                              {on ? 'Selected' : 'Use this'}
                            </button>
                            {on ? (
                              <>
                                <button
                                  type="button"
                                  className="btn"
                                  disabled={!!bag.busy}
                                  onClick={() => {
                                    bag.focus = `${i}-line`
                                    redraw()
                                  }}
                                >
                                  Ask chat to tweak
                                </button>
                                <button type="button" className="btn pri" disabled={!!bag.busy} onClick={generateScript}>
                                  {bag.busy === 'script' ? 'Writing…' : 'Generate script'}
                                </button>
                              </>
                            ) : null}
                          </div>
                        </div>
                      )
                    })
                  ) : !bag.busy ? <p className="mut">After Commit, generate 3–4 options. Then pick one card.</p> : null}
                </div>
              </>
            )}
          </div>
          <Chat onSay={say} />
        </div>
      )}
      {bag.step === 1 && <Script redraw={redraw} say={say} />}
      {bag.step === 2 && <Resources rec={rec} redraw={redraw} move={move} />}
      {bag.step === 3 && <Plan redraw={redraw} move={move} />}
      {bag.step === 4 && <Review redraw={redraw} />}
      {bag.step === 5 && <Publish redraw={redraw} token={token} clientId={clientId} />}
    </div>
  )
}

function OwnAngle({ onAdd, disabled }) {
  const ref = useRef(null)
  return (
    <form
      className="own-angle"
      onSubmit={(e) => {
        e.preventDefault()
        if (disabled) return
        onAdd(ref.current?.value || '')
        if (ref.current) ref.current.value = ''
      }}
    >
      <input ref={ref} placeholder="Add your own angle…" disabled={disabled} />
      <button className="btn" type="submit" disabled={disabled}>Add</button>
    </form>
  )
}

function Chat({ onSay }) {
  const ref = useRef(null)
  const log = useRef(null)
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight }, [bag.chat.length, bag.busy])
  const focusMatch = String(bag.focus || '').match(/^(\d+)-(line|point \d+)$/)
  const target = focusMatch
    ? `option ${Number(focusMatch[1]) + 1}`
    : ''
  const boardHint = bag.step === 0 && bag.ideatePhase === 'board'
  const waiting = !!bag.busy
  return (
    <div className="box w chat">
      <h3>Talk it through</h3>
      {waiting ? (
        <div className="mut">Working — wait until the board or options finish updating.</div>
      ) : target ? (
        <div className="mut">Tweaking: {target}</div>
      ) : boardHint ? (
        <div className="mut">Ask for more angles on a theme.</div>
      ) : (
        <div className="mut">Select an option with “Use this”, then ask for a tweak here.</div>
      )}
      <div className="log" ref={log}>
        {bag.chat.map((m, i) => <div key={i} className={`m ${m.r}`}>{m.t}</div>)}
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); onSay(ref.current.value); ref.current.value = '' }}>
        <input ref={ref} placeholder={waiting ? 'Wait…' : target ? `Tweak ${target}` : boardHint ? 'More angles about…' : 'Ask for a change'} disabled={waiting} />
        <button className="btn" type="submit" disabled={waiting}>Send</button>
      </form>
    </div>
  )
}

function Nav({ back, next, label, ok = true }) {
  return (
    <div className="nav">
      <span>{back ? <button type="button" className="btn" onClick={back}>Back</button> : null}</span>
      {next ? <button type="button" className="btn pri" disabled={!ok} onClick={next}>{label}</button> : null}
    </div>
  )
}

function Script({ redraw, say }) {
  const words = bag.sections.map((s) => s.text).join(' ').split(/\s+/).filter(Boolean).length
  return (
    <div className="cols">
      <div>
        <div className="box w">
          <div className="row">
            <div className="g"><h3>Script</h3><div className="mut">{(bag.committed?.text || bag.cluster || 'Idea').slice(0, 48)} · {bag.videoType} · {bag.opening} · {bag.length}. Click a paragraph, then ask the chat to change it.</div></div>
          </div>
          {bag.suggestion?.line ? <p><b>{bag.suggestion.line}</b></p> : null}
        </div>
        {bag.busy === 'script' && !bag.sections.length ? <div className="slot">Writing the script…</div> : null}
        {bag.sections.map((s, i) => (
          <div key={s.id} className={`para${bag.focus === s.id ? ' on' : ''}`} onClick={() => { bag.focus = s.id; redraw() }}>
            <div className="lab">{s.id}</div>
            <textarea value={s.text} onChange={(e) => { bag.sections[i].text = e.target.value; bag.script[i] = e.target.value; redraw() }} />
          </div>
        ))}
        {!bag.sections.length && bag.busy !== 'script' ? <div className="slot">Generate a script from the suggestion first.</div> : null}
        <p className="mut">{words} words · about {Math.max(1, Math.round(words / 2.4))} seconds</p>
        <Nav back={() => goStep(0, redraw)} next={() => goStep(2, redraw)} label="Add voice and images" ok={bag.sections.some((s) => s.text.trim())} />
      </div>
      <Chat onSay={say} />
    </div>
  )
}

function Resources({ rec, redraw, move }) {
  const pages = bag.sections.length
    ? bag.sections
    : bag.script.filter((line) => line.trim()).map((text, i) => ({ id: `Part ${i + 1}`, text }))
  function addImages(files) {
    ;[...files].forEach((f) => {
      const reader = new FileReader()
      reader.onloadend = () => {
        if (typeof reader.result === 'string') {
          bag.imgs.push(reader.result)
          redraw()
        }
      }
      reader.readAsDataURL(f)
    })
  }
  function addAudioFile(file) {
    const reader = new FileReader()
    reader.onloadend = () => {
      if (typeof reader.result === 'string') {
        bag.voice = reader.result
        redraw()
      }
    }
    reader.readAsDataURL(file)
  }
  return (
    <>
      <div className={`box w readbox${bag.rec ? ' live' : ''}`}>
        <div className="row">
          <h3>{bag.rec ? 'Read this aloud' : 'Script'}</h3>
          {bag.rec ? <span className="recdot">Recording {fmtRecMs(bag.recMs)}</span> : null}
        </div>
        {pages.length ? pages.map((part) => (
          <p key={part.id}><small>{part.id}</small>{spoken(part.text)}</p>
        )) : <p className="mut">The script will sit here while you record. Generate one first.</p>}
      </div>
      <div className={`box w${bag.rec ? ' is-waiting' : ''}`}>
        <h3>Voiceover</h3>
        {bag.rec ? (
          <div className="rec-panel">
            <div className="wait-banner" role="status" aria-live="polite">
              <span className="pulse" aria-hidden />
              <div>
                <b>Recording in progress — {fmtRecMs(bag.recMs)}</b>
                <div className="mut">Read the script above. Click Stop when you finish the take.</div>
              </div>
            </div>
            <button type="button" className="btn pri" onClick={rec}>Stop recording</button>
          </div>
        ) : bag.voice ? (
          <>
            <audio controls src={bag.voice} style={{ width: '100%' }} />
            <div className="row" style={{ marginTop: 8 }}>
              <button type="button" className="btn pri" onClick={rec}>Redo the take</button>
              <button type="button" className="btn" onClick={() => { bag.voice = null; redraw() }}>Remove</button>
            </div>
          </>
        ) : (
          <div className="row">
            <button type="button" className="btn pri" onClick={rec}>Record voiceover</button>
            <label className="btn" style={{ margin: 0 }}>Upload audio<input type="file" accept="audio/*" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) addAudioFile(f) }} /></label>
          </div>
        )}
      </div>
      <div className="box w">
        <h3>Images</h3>
        <div className="mut" style={{ marginBottom: 8 }}>Scans, clinic stills. Drop is add. Remove from the corner.</div>
        <div className="grid">
          {bag.imgs.map((url, i) => (
            <div className="img" key={`${i}-${url.slice(0, 24)}`} style={{ backgroundImage: `url(${url})` }} draggable onDragStart={(e) => e.dataTransfer.setData('i', String(i))} onDragOver={(e) => e.preventDefault()} onDrop={(e) => move(bag.imgs, Number(e.dataTransfer.getData('i')), i)}>
              <button type="button" onClick={() => { bag.imgs.splice(i, 1); redraw() }}>×</button>
            </div>
          ))}
          <label className="slot" style={{ aspectRatio: '1', display: 'flex', alignItems: 'center', justifyContent: 'center', margin: 0 }}>+ Add<input type="file" accept="image/*" multiple hidden onChange={(e) => addImages(e.target.files || [])} /></label>
        </div>
      </div>
      <Nav back={() => goStep(1, redraw)} next={() => goStep(3, redraw)} label="Plan the shots" />
    </>
  )
}

function Plan({ redraw, move }) {
  const canRequest = !!bag.script.filter((x) => x.trim()).length && (bag.planMode === 'editor' || bag.shots.length > 0)
  const pickSelf = () => {
    const sc = bag.script.filter((x) => x.trim())
    const v = ['Doctor to camera', 'Scan or X-ray on screen', 'Clinic still, slow zoom', 'Text on screen, key point']
    bag.planMode = 'self'
    bag.shots = sc.map((x, j) => ({
      see: j === 0 ? v[0] : v[(j % 3) + 1],
      said: x,
      img: bag.imgs.length && j > 0 ? (j - 1) % bag.imgs.length : '',
    }))
    redraw()
  }
  const pickEditor = () => {
    bag.planMode = 'editor'
    bag.shots = []
    bag.chat = [...(bag.chat || []).slice(-30), { r: 'a', t: 'Got it — the editor will build the shot plan from your script and voice.' }]
    redraw()
  }
  return (
    <div className="cols" style={{ gridTemplateColumns: '1fr 300px' }}>
      <div>
        <h3>Shot plan</h3>
        <p className="mut" style={{ margin: '6px 0 14px' }}>Who should make the shot list?</p>
        <div className="plan-simple">
          <button type="button" className={`btn${bag.planMode === 'self' ? ' pri' : ''}`} onClick={pickSelf}>
            Generate plan
          </button>
          <button type="button" className={`btn${bag.planMode === 'editor' ? ' pri' : ''}`} onClick={pickEditor}>
            Let the editor plan it
          </button>
        </div>
        {bag.planMode === 'editor' ? (
          <p className="mut" style={{ margin: '14px 0' }}>Editor will build the shots from your script and voice. You can request the video now.</p>
        ) : null}
        {bag.planMode === 'self' ? (
          <>
            {bag.shots.length ? bag.shots.map((s, i) => (
              <div className="item" key={i} style={{ alignItems: 'flex-start' }} draggable onDragStart={(e) => e.dataTransfer.setData('i', String(i))} onDragOver={(e) => e.preventDefault()} onDrop={(e) => move(bag.shots, Number(e.dataTransfer.getData('i')), i)}>
                <span className="hd">⋮⋮</span><b style={{ width: 24 }}>{i + 1}</b>
                <div className="g">
                  <input value={s.see} placeholder="We see…" onChange={(e) => { s.see = e.target.value; redraw() }} />
                  <input value={s.said} placeholder="Said…" style={{ marginTop: 6 }} onChange={(e) => { s.said = e.target.value; redraw() }} />
                </div>
                <button type="button" className="x" onClick={() => { bag.shots.splice(i, 1); redraw() }}>×</button>
              </div>
            )) : null}
            <button type="button" className="btn" style={{ marginTop: 10 }} onClick={() => { bag.planMode = 'self'; bag.shots.push({ see: '', said: '', img: '' }); redraw() }}>Add shot</button>
          </>
        ) : null}
        <Nav back={() => goStep(2, redraw)} />
      </div>
      <div className="box">
        <h3>Sent to the team</h3>
        <p>
          Script: {bag.script.filter((x) => x.trim()).length} lines<br />
          Voice: {bag.voice ? 'attached' : 'not recorded'}<br />
          Images: {bag.imgs.length}<br />
          Plan: {bag.planMode === 'editor' ? 'editor will plan' : (bag.shots.length ? `${bag.shots.length} shots` : 'not set')}
        </p>
        <button
          type="button"
          className="btn pri"
          style={{ width: '100%' }}
          disabled={!canRequest}
          onClick={() => {
            bag.notes = []
            bag.step = 4
            bag.max = Math.max(bag.max || 0, 4)
            queueEditorCut(redraw, { revised: false })
          }}
        >
          Request video
        </button>
      </div>
    </div>
  )
}

function Review({ redraw }) {
  const [, tick] = useState(0)
  const [activeReel, setActiveReel] = useState(SAMPLE_REELS[0].id)
  const sec = Number(bag.cutSec) || 0
  const activeMeta = SAMPLE_REELS.find((r) => r.id === activeReel) || SAMPLE_REELS[0]
  const activeSrc = bag.url
    ? sampleReelUrl(activeMeta.id, false)
    : null

  useEffect(() => {
    // Replace broken remote / mock URLs from older drafts with the local sample file.
    if (bag.url && (/mock:\/\//.test(String(bag.url)) || /gtv-videos-bucket|googleapis/.test(String(bag.url)))) {
      bag.url = sampleCutUrl(false)
      bag.cutSec = 0
      redraw({ skipPersist: true })
      return
    }
    if (bag.url || editorCutTimer) return
    queueEditorCut(redraw, { revised: !!bag.rev, delayMs: 700 })
  }, [redraw])

  if (!bag.url) {
    return (
      <div className="wait">
        <span className="pulse" />
        <h2>{bag.rev ? 'Changes are with the editor' : 'Editor is cutting the video'}</h2>
        <p className="mut">Hang on — sample reel drafts will show here for review in a moment.</p>
        <p>Sent: {bag.script.filter((x) => x.trim()).length} script lines · {bag.voice ? 'voice' : 'no voice'} · {bag.imgs.length} images · {bag.planMode === 'editor' ? 'editor will plan shots' : `${bag.shots.length} shots`}{bag.rev ? ` · revision ${bag.rev}` : ''}</p>
      </div>
    )
  }

  const addNote = () => {
    const el = document.getElementById('pv-note')
    const text = el?.value?.trim()
    if (!text) return
    const t = Math.floor(Number(bag.cutSec) || 0)
    bag.notes.push({ t: fmtCutTime(t), x: text, reel: activeMeta.label })
    el.value = ''
    redraw()
  }

  return (
    <div className="cols" style={{ gridTemplateColumns: '1fr 320px' }}>
      <div>
        <div className="review-sample-banner" role="status">
          <b>Sample reels only.</b>
          {' '}These are placeholder cuts so you can review the format. Our team is still working on your real video — the final edit will replace these when ready.
        </div>
        <div className="mut" style={{ marginBottom: 10 }}>From the editor · sample pack v{(bag.rev || 0) + 1} · tap a reel to preview</div>
        <div className="reel-strip" role="list">
          {SAMPLE_REELS.map((reel) => {
            const on = reel.id === activeReel
            return (
              <button
                key={reel.id}
                type="button"
                role="listitem"
                className={`reel-card${on ? ' on' : ''}`}
                onClick={() => {
                  setActiveReel(reel.id)
                  bag.cutSec = 0
                  tick((n) => n + 1)
                }}
              >
                <span className="reel-card-label">{reel.label}</span>
                <span className="reel-card-frame">
                  <video
                    muted
                    playsInline
                    preload="metadata"
                    src={sampleReelUrl(reel.id, false)}
                    onLoadedMetadata={(e) => {
                      try { e.currentTarget.currentTime = 0.05 } catch { /* ignore */ }
                    }}
                  />
                </span>
                <span className="reel-card-cap">{reel.caption}</span>
              </button>
            )
          })}
        </div>
        <div className="reel-player">
          <div className="reel-player-frame">
            <video
              key={activeSrc}
              controls
              playsInline
              preload="auto"
              src={activeSrc}
              onTimeUpdate={(e) => {
                bag.cutSec = e.currentTarget.currentTime || 0
                tick((n) => n + 1)
              }}
              onError={() => {
                bag.chat = [...(bag.chat || []).slice(-30), { r: 'a', t: 'Could not play the sample reel. Reloading…' }]
                bag.url = `${SAMPLE_EDITOR_CUT}?retry=${Date.now()}`
                redraw()
              }}
            />
          </div>
          <p className="mut" style={{ marginTop: 8 }}>{activeMeta.label} · {activeMeta.caption}</p>
        </div>
        {bag.st === 'accepted' ? <p><b>Accepted.</b></p> : null}
      </div>
      <div className="box w">
        <h3>Notes</h3>
        {bag.notes.length ? bag.notes.map((note) => (
          <div className="item" key={`${note.reel || ''}${note.t}${note.x}`}>
            <b>{note.reel ? `${note.reel} · ${note.t}` : note.t}</b>
            <span className="g">{note.x}</span>
          </div>
        )) : <p className="mut">Pause a sample reel and add a note at that moment.</p>}
        <textarea id="pv-note" placeholder="What should change here?" />
        <button type="button" className="btn" style={{ marginTop: 6 }} onClick={addNote}>Add note at {fmtCutTime(sec)}</button>
        <hr />
        <div className="row">
          <button
            type="button"
            className="btn"
            disabled={!bag.notes.length}
            onClick={() => {
              bag.rev = (bag.rev || 0) + 1
              const kept = [...bag.notes]
              bag.notes = []
              bag.chat = [...(bag.chat || []).slice(-30), { r: 'a', t: `Sent ${kept.length} note${kept.length === 1 ? '' : 's'} to the editor.` }]
              queueEditorCut(redraw, { revised: true, delayMs: 1100 })
            }}
          >
            Ask for changes
          </button>
          <button type="button" className="btn pri" onClick={() => { bag.st = 'accepted'; goStep(5, redraw) }}>Accept video</button>
        </div>
      </div>
    </div>
  )
}

function Publish({ redraw, token, clientId }) {
  const p = bag.pub
  const T = bag.script.filter((x) => x.trim())
  const [connLoading, setConnLoading] = useState(true)

  if (!p.title && !p.cap) {
    p.title = bag.suggestion?.line || T[0] || ''
    p.cap = `${(bag.suggestion?.points || T.slice(1)).join('\n')}\n\n#${(bag.cluster || 'health').replace(/\W/g, '')}`
  }
  if (!p.time) {
    p.time = defaultIstSchedTomorrow(8, 0)
  }

  useEffect(() => {
    if (!token || !clientId) {
      setConnLoading(false)
      return undefined
    }
    let stop = false
    setConnLoading(true)
    ;(async () => {
      const [ig, fb] = await Promise.all([
        api.getInstagramConfig(token, clientId).catch(() => null),
        api.getFacebookConfig(token, clientId).catch(() => null),
      ])
      if (stop) return
      const igConn = ig?.connection || {}
      const fbConn = fb?.connection || {}
      const igOk = !!(igConn.connected || igConn.instagram_user_id)
      const fbOk = !!(
        (fbConn.connected || fbConn.facebook_user_id)
        && fbConn.selected_page_id
      )
      bag.conn = {
        ...bag.conn,
        Instagram: igOk,
        Facebook: fbOk,
        YouTube: false,
        InstagramUsername: igConn.instagram_username || '',
        FacebookPage: fbConn.selected_page_name || '',
      }
      // Always pre-check Instagram when already connected in Connections.
      if (igOk) p.ch.Instagram = true
      if (!fbOk) p.ch.Facebook = false
      setConnLoading(false)
      redraw({ skipPersist: true })
    })()
    return () => { stop = true }
  }, [token, clientId])

  const targets = () => {
    const list = []
    if (p.ch.Instagram && bag.conn.Instagram) list.push('instagram')
    if (p.ch.Facebook && bag.conn.Facebook) list.push('facebook')
    return list
  }

  async function publishNow() {
    const t = targets()
    if (!t.length || p.busy) return
    p.busy = 'publish'
    p.error = ''
    redraw({ skipPersist: true })
    try {
      const out = await api.publishContentReel(token, clientId, {
        caption: p.cap,
        title: p.title,
        targets: t,
        use_sample: true,
      })
      p.done = 'now'
      p.live = true
      p.socialPostId = out?.post_id || null
      p.instagramPermalink = out?.instagram_permalink || ''
      p.facebookPermalink = out?.facebook_permalink || ''
      p.error = ''
    } catch (err) {
      p.error = err?.message || 'Publish failed.'
    }
    p.busy = ''
    redraw()
  }

  async function schedulePost() {
    const t = targets()
    if (!t.length || p.busy) return
    if (!p.time) {
      p.error = 'Pick a schedule time.'
      redraw({ skipPersist: true })
      return
    }
    p.busy = 'sched'
    p.error = ''
    redraw({ skipPersist: true })
    try {
      // datetime-local is IST wall clock; cron compares in Asia/Kolkata.
      const out = await api.scheduleContentReel(token, clientId, {
        caption: p.cap,
        title: p.title,
        targets: t,
        scheduled_at: inputToScheduledAt(p.time),
        use_sample: true,
      })
      const post = out?.post || out
      p.done = 'sched'
      p.live = true
      p.socialPostId = post?.id || null
      p.error = ''
    } catch (err) {
      p.error = err?.message || 'Schedule failed.'
    }
    p.busy = ''
    redraw()
  }

  async function pullBack() {
    if (!p.socialPostId || p.busy) {
      p.done = false
      p.live = false
      redraw()
      return
    }
    p.busy = 'pull'
    redraw({ skipPersist: true })
    try {
      await api.removeSocialPostFromQueue(token, clientId, p.socialPostId)
      p.done = false
      p.live = false
      p.socialPostId = null
      p.error = ''
    } catch (err) {
      p.error = err?.message || 'Could not unschedule.'
    }
    p.busy = ''
    redraw()
  }

  if (p.done) {
    const channels = Object.keys(p.ch).filter((k) => p.ch[k] && bag.conn[k])
    return (
      <div className="wait">
        <h2>{p.done === 'now' ? 'Published to Meta' : 'Scheduled on Meta'}</h2>
        <p>
          {channels.join(', ') || 'Selected channels'}
          {p.done === 'now' ? '' : ` · ${String(p.time || '').replace('T', ' ')}`}
        </p>
        {p.instagramPermalink ? (
          <p><a href={p.instagramPermalink} target="_blank" rel="noreferrer">Open on Instagram</a></p>
        ) : null}
        {p.facebookPermalink ? (
          <p><a href={p.facebookPermalink} target="_blank" rel="noreferrer">Open on Facebook</a></p>
        ) : null}
        {p.done === 'now' && !p.instagramPermalink && !p.facebookPermalink ? (
          <p className="mut">Posted. It can take a minute to appear on the profile.</p>
        ) : null}
        {p.done === 'sched' ? (
          <button type="button" className="btn" disabled={!!p.busy} onClick={pullBack}>
            {p.busy === 'pull' ? 'Pulling back…' : 'Pull back'}
          </button>
        ) : null}
        {p.error ? <p style={{ color: '#991b1b', marginTop: 10 }}>{p.error}</p> : null}
      </div>
    )
  }

  const covers = [...bag.imgs.map((u) => ({ u })), { t: p.title }]
  const canPublish = targets().length > 0 && !p.busy
  return (
    <div className="cols" style={{ gridTemplateColumns: '1fr 320px' }}>
      <div className="box w">
        <h3>Title and caption</h3>
        <div className="mut">Drafted from your script. This caption goes live on Instagram / Facebook.</div>
        <label>Title</label><input value={p.title} onChange={(e) => { p.title = e.target.value; redraw() }} />
        <label>Caption</label><textarea rows={6} value={p.cap} onChange={(e) => { p.cap = e.target.value; redraw() }} />
        <label>Cover</label>
        <div className="cov">{covers.map((c, i) => <button type="button" key={i} className={p.cover === i ? 'on' : ''} style={c.u ? { backgroundImage: `url(${c.u})` } : undefined} onClick={() => { p.cover = i; redraw() }}>{c.t ? c.t.slice(0, 40) : ''}</button>)}</div>
        <p className="mut" style={{ marginTop: 10 }}>
          Publishes the sample editor cut as a real Reel while your team finishes the final edit.
        </p>
      </div>
      <div className="box">
        <h3>Where and when</h3>
        {connLoading ? <p className="mut">Checking connections…</p> : null}
        {['Instagram', 'Facebook'].map((c) => (
          <div className="plat" key={c}>
            <label style={{ margin: 0 }}>
              <input
                type="checkbox"
                style={{ width: 'auto' }}
                disabled={!bag.conn[c] || !!p.busy}
                checked={!!p.ch[c] && !!bag.conn[c]}
                onChange={(e) => { p.ch[c] = e.target.checked; redraw() }}
              />{' '}
              {c}
            </label>
            {bag.conn[c] ? (
              <span className="mut">
                Connected
                {c === 'Instagram' && bag.conn.InstagramUsername ? ` · @${bag.conn.InstagramUsername}` : ''}
                {c === 'Facebook' && bag.conn.FacebookPage ? ` · ${bag.conn.FacebookPage}` : ''}
              </span>
            ) : (
              <Link className="btn" to={`/clients/${clientId}/profile/connections/${c.toLowerCase()}`}>
                Connect {c}
              </Link>
            )}
          </div>
        ))}
        <div className="plat">
          <label style={{ margin: 0 }}>
            <input type="checkbox" style={{ width: 'auto' }} disabled checked={false} onChange={() => {}} /> YouTube
          </label>
          <span className="mut">Use tracker upload</span>
        </div>
        <label>Time (IST)</label>
        <input type="datetime-local" value={p.time} disabled={!!p.busy} onChange={(e) => { p.time = e.target.value; redraw() }} />
        <div style={{ marginTop: 8 }}>
          <button type="button" className="btn" disabled={!!p.busy} onClick={() => setWhen('now', redraw)}>Now</button>{' '}
          <button type="button" className="btn" disabled={!!p.busy} onClick={() => setWhen('eve', redraw)}>Today 7pm</button>{' '}
          <button type="button" className="btn" disabled={!!p.busy} onClick={() => setWhen('tom', redraw)}>Tomorrow 8am</button>
        </div>
        <p className="mut" style={{ marginTop: 6 }}>{IST_SCHEDULE_HINT}</p>
        {p.error ? <p style={{ color: '#991b1b', marginTop: 10, fontSize: 13 }}>{p.error}</p> : null}
        <div className="row" style={{ marginTop: 14, gap: 8 }}>
          <button type="button" className="btn pri" style={{ flex: 1 }} disabled={!canPublish} onClick={publishNow}>
            {p.busy === 'publish' ? 'Publishing…' : 'Publish now'}
          </button>
          <button type="button" className="btn" style={{ flex: 1 }} disabled={!canPublish} onClick={schedulePost}>
            {p.busy === 'sched' ? 'Scheduling…' : 'Schedule'}
          </button>
        </div>
        <p className="mut">Publishes a real Reel to your connected Meta account. Timed schedules publish within about 15 minutes in IST.</p>
      </div>
    </div>
  )
}

function setWhen(v, redraw) {
  if (v === 'now') bag.pub.time = toIstInputValue(new Date())
  else bag.pub.time = istPresetInput(v)
  redraw()
}

