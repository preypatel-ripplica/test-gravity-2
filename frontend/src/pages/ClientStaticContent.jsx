import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import api from '../api'
import { loadStaticLibrary, saveStaticLibrary } from '../utils/staticDraftStore'
import { defaultIstSchedTomorrow, inputToScheduledAt, IST_SCHEDULE_HINT } from '../utils/istSchedule'
import './ClientStaticContent.css'

const STEPS = [
  ['Plan', 'What to post'],
  ['Resources', 'Images you have'],
  ['Create', 'AI or designer'],
  ['Publish', 'Post or schedule'],
]

const KINDS = [
  ['tip', 'Tip'],
  ['educational', 'Educational'],
  ['myth', 'Myth bust'],
  ['promotional', 'Promotional'],
  ['announcement', 'Announcement'],
  ['other', 'Other'],
]
const LANGS = [
  ['english', 'English'],
  ['hinglish', 'Hinglish'],
  ['hindi', 'Hindi'],
]
const FALLBACK_IDEAS = {
  tip: [
    'One simple habit that protects kidney health every day',
    'What to do the morning after a low testosterone report',
  ],
  educational: [
    'Why one lab report is not enough to start treatment',
    'How repeat testing changes the diagnosis',
  ],
  myth: [
    'Myth: weak urine stream always means surgery',
    'Myth: no pain means the report can be ignored',
  ],
  promotional: [
    'When to book a consult after confusing lab results',
    'Same-week consult slots for urinary symptoms',
  ],
  announcement: [
    'Clinic update patients should know this week',
    'New FAQ reel series starting this month',
  ],
  other: [
    'A patient question we hear every week',
    'One line patients screenshot and share',
  ],
}

function assetUrl(path) {
  if (!path) return ''
  if (/^https?:\/\//i.test(path) || path.startsWith('blob:') || path.startsWith('data:')) return path
  const base = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
  return `${base}${path.startsWith('/') ? '' : '/'}${path}`
}

function blankPiece(partial = {}) {
  const id = partial.id || `s${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`
  const step = Number(partial.step)
  const max = Number(partial.max)
  return {
    id,
    title: partial.title || 'New post',
    updatedAt: Number(partial.updatedAt) || Date.now(),
    step: Number.isFinite(step) ? step : 0,
    max: Math.max(Number.isFinite(max) ? max : 0, Number.isFinite(step) ? step : 0),
    kind: partial.kind || 'tip',
    language: partial.language || 'hinglish',
    idea: partial.idea || '',
    similarPosts: Array.isArray(partial.similarPosts)
      ? partial.similarPosts
      : (partial.similarPost && typeof partial.similarPost === 'object' ? [partial.similarPost] : []),
    imgs: Array.isArray(partial.imgs) ? partial.imgs : [],
    createMode: partial.createMode || '',
    busy: '',
    socialPostId: partial.socialPostId || '',
    topicId: partial.topicId || '',
    imageUrl: partial.imageUrl || '',
    brief: partial.brief && typeof partial.brief === 'object'
      ? partial.brief
      : { headline: '', subheadline: '', caption: '', cta: '' },
    targets: partial.targets && typeof partial.targets === 'object'
      ? partial.targets
      : { Instagram: true, Facebook: false },
    schedTime: partial.schedTime || '',
    done: partial.done || '',
    designerNote: partial.designerNote || '',
    refinePrompt: partial.refinePrompt || '',
    instagramPermalink: partial.instagramPermalink || '',
    facebookPermalink: partial.facebookPermalink || '',
  }
}

const library = { clientId: '', activeId: '', pieces: [], ready: false, savedAt: 0 }
let bag = blankPiece()
let bumpRelay = () => {}

function pieceTitle(p) {
  return (p.brief?.headline || p.idea || p.title || 'New post').replace(/\s+/g, ' ').trim().slice(0, 72) || 'New post'
}

function serializePiece(p) {
  return {
    id: p.id,
    title: pieceTitle(p),
    updatedAt: p.updatedAt || Date.now(),
    step: Number(p.step) || 0,
    max: Math.max(Number(p.max) || 0, Number(p.step) || 0),
    kind: p.kind || 'tip',
    language: p.language || 'hinglish',
    idea: p.idea || '',
    similarPosts: Array.isArray(p.similarPosts) ? p.similarPosts : [],
    imgs: Array.isArray(p.imgs) ? p.imgs : [],
    createMode: p.createMode || '',
    socialPostId: p.socialPostId || '',
    topicId: p.topicId || '',
    imageUrl: p.imageUrl || '',
    brief: p.brief || { headline: '', subheadline: '', caption: '', cta: '' },
    instagramPermalink: p.instagramPermalink || '',
    facebookPermalink: p.facebookPermalink || '',
    targets: p.targets || { Instagram: true, Facebook: false },
    schedTime: p.schedTime || '',
    done: p.done || '',
    designerNote: p.designerNote || '',
    refinePrompt: p.refinePrompt || '',
  }
}

function syncBag() {
  if (!bag?.id) return
  bag.title = pieceTitle(bag)
  bag.updatedAt = Date.now()
  const idx = library.pieces.findIndex((p) => p.id === bag.id)
  if (idx >= 0) library.pieces[idx] = bag
  else {
    library.pieces = [bag, ...library.pieces]
    library.activeId = bag.id
  }
}

function persist() {
  if (!library.clientId || !library.ready) return Promise.resolve(false)
  syncBag()
  const payload = {
    activeId: library.activeId,
    pieces: library.pieces.map(serializePiece),
    savedAt: Date.now(),
  }
  return saveStaticLibrary(library.clientId, payload).then((ok) => {
    library.savedAt = Date.now()
    bumpRelay()
    return ok
  })
}

async function loadLib(clientId, gen = null) {
  library.clientId = clientId
  library.ready = false
  const stored = await loadStaticLibrary(clientId)
  if (gen != null && library._loadGen !== gen) return false
  if (stored?.pieces?.length) {
    library.pieces = stored.pieces.map((p) => blankPiece(p))
    library.activeId = stored.activeId
    bag = library.pieces.find((p) => p.id === library.activeId) || library.pieces[0]
    library.ready = true
    library.savedAt = stored.savedAt || Date.now()
    return true
  }
  bag = blankPiece()
  library.pieces = [bag]
  library.activeId = bag.id
  library.ready = true
  library.savedAt = Date.now()
  return true
}

function goStep(step, redraw) {
  bag.step = step
  bag.max = Math.max(bag.max || 0, step)
  redraw()
}

function defaultSchedTime() {
  return defaultIstSchedTomorrow(9, 0)
}

function Nav({ back, next, label, ok = true }) {
  return (
    <div className="navrow">
      {back ? <button type="button" className="btn" onClick={back}>Back</button> : <span />}
      {next ? <button type="button" className="btn pri" disabled={!ok} onClick={next}>{label}</button> : null}
    </div>
  )
}

export default function ClientStaticContent() {
  const { clientId } = useParams()
  const { token, user } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const [, bump] = useState(0)
  const [hydrated, setHydrated] = useState(false)
  const [setupCue, setSetupCue] = useState(false)
  const [pastPosts, setPastPosts] = useState([])
  const [pastLoading, setPastLoading] = useState(false)
  const [pastError, setPastError] = useState('')
  const [topicIdeas, setTopicIdeas] = useState([])
  const [conn, setConn] = useState({
    Instagram: false,
    Facebook: false,
    InstagramUsername: '',
    FacebookPage: '',
    loading: true,
  })
  const fileRef = useRef(null)
  const who = (user?.clients || []).find((c) => c.id === clientId || c.client_id === clientId)?.name || 'Your account'

  const redraw = (opts = {}) => {
    if (!opts.skipPersist) persist()
    bump((n) => n + 1)
  }
  bumpRelay = () => bump((n) => n + 1)

  useLayoutEffect(() => {
    if (!clientId) return undefined
    let cancelled = false
    const loadGen = (library._loadGen = (library._loadGen || 0) + 1)
    setHydrated(false)
    ;(async () => {
      const ok = await loadLib(clientId, loadGen)
      if (cancelled || !ok || library._loadGen !== loadGen) return
      setHydrated(true)
      bump((n) => n + 1)
    })()
    return () => {
      cancelled = true
      if (library.ready && library._loadGen === loadGen) persist()
    }
  }, [clientId])

  useEffect(() => {
    if (searchParams.get('setup') !== 'connected') return
    setSetupCue(true)
    const next = new URLSearchParams(searchParams)
    next.delete('setup')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams])

  useEffect(() => {
    if (!hydrated || !clientId) return undefined
    const pulse = setInterval(() => { if (library.ready) persist() }, 8000)
    const onHide = () => { if (library.ready) persist() }
    window.addEventListener('beforeunload', onHide)
    return () => {
      clearInterval(pulse)
      window.removeEventListener('beforeunload', onHide)
      if (library.ready) persist()
    }
  }, [hydrated, clientId])

  useEffect(() => {
    if (!hydrated || !token || !clientId) return undefined
    let stop = false
    setPastLoading(true)
    setPastError('')
    setConn((c) => ({ ...c, loading: true }))
    Promise.all([
      api.getInstagramMedia(token, clientId, 24).catch((err) => ({ __err: err })),
      api.getSocialPostSources(token, clientId).catch(() => ({})),
      api.getInstagramConfig(token, clientId).catch(() => null),
      api.getFacebookConfig(token, clientId).catch(() => null),
    ])
      .then(([mediaRes, sources, ig, fb]) => {
        if (stop) return
        if (mediaRes?.__err) {
          setPastPosts([])
          setPastError(mediaRes.__err?.message || 'Could not load past posts.')
        } else {
          const media = (mediaRes?.media || mediaRes?.items || [])
            .filter((m) => m && (m.media_type === 'IMAGE' || m.media_type === 'CAROUSEL_ALBUM' || !m.media_type))
            .map((m) => ({
              id: m.id,
              caption: (m.caption || '').replace(/\s+/g, ' ').trim(),
              thumb: m.thumbnail_url || m.media_url || '',
              url: m.media_url || m.thumbnail_url || '',
              permalink: m.permalink || '',
              timestamp: m.timestamp || '',
            }))
            .filter((m) => m.thumb || m.caption)
          setPastPosts(media)
          setPastError('')
        }
        const fromScripts = (sources?.scripted_items || [])
          .map((item) => (item.topic_text || '').replace(/\s+/g, ' ').trim())
          .filter(Boolean)
        const fromKeywords = (sources?.recommended_keywords || [])
          .map((item) => (item.topic_text || '').replace(/\s+/g, ' ').trim())
          .filter(Boolean)
        const seen = new Set()
        const merged = []
        for (const text of [...fromKeywords, ...fromScripts]) {
          const key = text.toLowerCase()
          if (seen.has(key) || text.length < 8) continue
          seen.add(key)
          merged.push(text.slice(0, 120))
          if (merged.length >= 10) break
        }
        setTopicIdeas(merged)

        const igConn = ig?.connection || {}
        const fbConn = fb?.connection || {}
        const igOk = !!(igConn.connected || igConn.instagram_user_id)
        const fbOk = !!(fbConn.connected && fbConn.selected_page_id)
        setConn({
          Instagram: igOk,
          Facebook: fbOk,
          InstagramUsername: igConn.instagram_username || '',
          FacebookPage: fbConn.selected_page_name || '',
          loading: false,
        })
        // Align targets with real Connections (don't leave IG checked when disconnected).
        bag.targets = {
          Instagram: igOk ? (bag.targets?.Instagram !== false) : false,
          Facebook: fbOk ? !!bag.targets?.Facebook : false,
        }
        if (igOk) bag.targets.Instagram = true
        bump((n) => n + 1)
      })
      .finally(() => { if (!stop) setPastLoading(false) })
    return () => { stop = true }
  }, [hydrated, token, clientId])

  function selectPiece(id) {
    if (!id || id === library.activeId) return
    persist()
    const next = library.pieces.find((p) => p.id === id)
    if (!next) return
    bag = next
    library.activeId = bag.id
    persist()
    bump((n) => n + 1)
  }

  function createPiece() {
    persist()
    bag = blankPiece({ title: `Post ${library.pieces.length + 1}` })
    library.pieces = [bag, ...library.pieces]
    library.activeId = bag.id
    redraw()
  }

  async function uploadFiles(files) {
    const list = [...(files || [])]
    for (const file of list) {
      if (!file?.type?.startsWith('image/')) continue
      bag.busy = 'upload'
      redraw({ skipPersist: true })
      try {
        const res = await api.uploadInstagramMedia(token, clientId, file)
        const url = res?.url
        if (url) bag.imgs = [...bag.imgs, url]
      } catch (err) {
        bag.designerNote = err?.message || 'Upload failed.'
      }
    }
    bag.busy = ''
    redraw()
  }

  function pickSimilar(post) {
    const list = Array.isArray(bag.similarPosts) ? [...bag.similarPosts] : []
    const idx = list.findIndex((p) => p.id === post.id)
    if (idx >= 0) {
      list.splice(idx, 1)
      bag.imgs = bag.imgs.filter((u) => u !== post.url)
    } else {
      list.push({
        id: post.id,
        caption: post.caption.slice(0, 280),
        thumb: post.thumb,
        url: post.url,
        permalink: post.permalink,
      })
      if (post.url && !bag.imgs.includes(post.url)) {
        bag.imgs = [post.url, ...bag.imgs].slice(0, 8)
      }
    }
    bag.similarPosts = list
    redraw()
  }

  async function generateAi({ refine = false } = {}) {
    if (bag.busy) return
    const refineNote = String(bag.refinePrompt || '').trim()
    if (refine && !refineNote) {
      bag.designerNote = 'Describe what to change, then click Ask AI to change.'
      redraw({ skipPersist: true })
      return
    }
    bag.busy = refine ? 'refine' : 'ai'
    bag.createMode = 'ai'
    bag.designerNote = ''
    redraw({ skipPersist: true })
    try {
      const similar = Array.isArray(bag.similarPosts) ? bag.similarPosts : []
      const prompt = [
        `Post type: ${bag.kind}`,
        `Language: ${bag.language} — write on-image text and caption in this language.`,
        `Topic / message: ${bag.idea}`,
        similar.length
          ? `Match the visual style and format of these previous posts (do not copy their text):\n${similar.map((s, i) => `${i + 1}. """${s.caption || 'see reference image'}"""`).join('\n')}\nThe new message is the Topic above.`
          : 'Create a clear, original static Instagram post for this topic. Clean modern layout, readable on-image text, no watermarks.',
        refine && refineNote
          ? [
              'This is a revision of an existing draft.',
              `Current headline: ${bag.brief?.headline || '(none)'}`,
              `Current caption: ${bag.brief?.caption || '(none)'}`,
              `User change request: ${refineNote}`,
              'Keep what still works; apply the requested changes to copy and artwork.',
            ].join('\n')
          : '',
      ].filter(Boolean).join('\n')
      const refs = [...bag.imgs]
      for (const s of similar) {
        if (s.url && !refs.includes(s.url)) refs.unshift(s.url)
      }
      // When refining, feed the current artwork back as a style/content reference.
      if (refine && bag.imageUrl && !refs.includes(bag.imageUrl)) {
        refs.unshift(bag.imageUrl)
      }
      const out = await api.generateSocialPostDraft(token, clientId, {
        source_type: 'idea',
        topic_text: bag.idea || bag.kind,
        topic_id: bag.topicId || undefined,
        post_kind: bag.kind,
        custom_prompt: prompt,
        reference_image_urls: refs.length ? refs.join(',') : undefined,
        reference_media_ids: similar.map((s) => s.id).filter(Boolean),
      })
      const post = out?.post || out
      bag.socialPostId = post.id
      bag.topicId = post.topic_id || bag.topicId
      bag.imageUrl = post.image_url || ''
      bag.brief = {
        headline: post.brief?.headline || '',
        subheadline: post.brief?.subheadline || '',
        caption: post.brief?.caption || '',
        cta: post.brief?.cta || '',
      }
      if (refine) bag.refinePrompt = ''
      bag.step = 2
      bag.max = Math.max(bag.max || 0, 2)
    } catch (err) {
      bag.designerNote = err?.message || (refine ? 'Could not update the post.' : 'Could not generate the post.')
    }
    bag.busy = ''
    redraw()
  }

  function requestDesigner() {
    bag.createMode = 'designer'
    bag.designerNote = 'Requested. Upload the final artwork when ready, add caption, then publish or schedule.'
    bag.step = 2
    bag.max = Math.max(bag.max || 0, 2)
    redraw()
  }

  async function saveDesignerDraft() {
    if (!bag.imageUrl || !bag.brief.caption.trim()) return
    bag.busy = 'save'
    redraw({ skipPersist: true })
    try {
      const out = await api.createManualSocialPostDraft(token, clientId, {
        topic_text: bag.idea || bag.kind,
        caption: bag.brief.caption,
        image_url: bag.imageUrl,
        headline: bag.brief.headline || bag.idea,
        subheadline: bag.brief.subheadline,
        cta: bag.brief.cta,
        post_kind: bag.kind,
      })
      const post = out?.post || out
      bag.socialPostId = post.id
      bag.topicId = post.topic_id || bag.topicId
      bag.imageUrl = post.image_url || bag.imageUrl
    } catch (err) {
      bag.designerNote = err?.message || 'Could not save designer draft.'
    }
    bag.busy = ''
    redraw()
  }

  function selectedTargets() {
    const list = []
    if (bag.targets.Instagram && conn.Instagram) list.push('instagram')
    if (bag.targets.Facebook && conn.Facebook) list.push('facebook')
    return list
  }

  function friendlyPublishError(err) {
    const raw = String(err?.message || '')
    const detail = raw.replace(/^HTTP \d{3}:\s*/i, '').trim()
    if (/pages_read_engagement/i.test(detail) || /pages_read_engagement/i.test(raw)) {
      return detail.includes('pages_read_engagement')
        ? detail
        : 'Facebook publish needs pages_read_engagement. Disconnect Facebook, reconnect, select the Page, then try again.'
    }
    if (/Facebook Page is not|Facebook could not publish|Facebook publish failed|Change Page|Page id in Plug/i.test(detail)) {
      return detail
    }
    if (/missing permissions|does not exist|error_subcode.:33|pages_manage_posts/i.test(raw)) {
      return 'Facebook could not publish to this Page. Open Connections → Facebook → Change Page (or Reconnect), select the Page again, then retry.'
    }
    if (/Instagram/i.test(detail) && /fail|error|expired|reconnect/i.test(detail)) {
      return detail.startsWith('Instagram') ? detail : `Instagram publish failed. ${detail}`
    }
    if (/HTTP \d{3}:/.test(raw) || raw.includes('{"error"')) {
      return 'Publish failed. Uncheck one channel and try again to see whether Instagram or Facebook is failing, or reconnect in Connections.'
    }
    return detail || raw || 'Publish failed.'
  }

  async function publishNow() {
    if (!bag.socialPostId || bag.busy) return
    const targets = selectedTargets()
    if (!targets.length) {
      bag.designerNote = 'Connect Instagram or Facebook in Connections, then select a channel.'
      redraw({ skipPersist: true })
      return
    }
    bag.busy = 'publish'
    bag.designerNote = ''
    redraw({ skipPersist: true })
    try {
      const out = await api.publishSocialPost(token, clientId, bag.socialPostId, bag.brief.caption, targets)
      bag.instagramPermalink = out?.instagram_permalink || ''
      bag.facebookPermalink = out?.facebook_permalink || ''
      bag.done = 'now'
      bag.step = 3
      bag.max = 3
    } catch (err) {
      bag.designerNote = friendlyPublishError(err)
    }
    bag.busy = ''
    redraw()
  }

  async function schedulePost() {
    if (!bag.socialPostId || bag.busy) return
    const targets = selectedTargets()
    if (!targets.length) {
      bag.designerNote = 'Connect Instagram or Facebook in Connections, then select a channel.'
      redraw({ skipPersist: true })
      return
    }
    if (!bag.schedTime) bag.schedTime = defaultSchedTime()
    bag.busy = 'sched'
    bag.designerNote = ''
    redraw({ skipPersist: true })
    try {
      await api.addSocialPostToQueue(
        token,
        clientId,
        bag.socialPostId,
        targets,
        inputToScheduledAt(bag.schedTime),
      )
      bag.done = 'sched'
      bag.step = 3
      bag.max = 3
    } catch (err) {
      bag.designerNote = err?.message || 'Schedule failed.'
    }
    bag.busy = ''
    redraw()
  }

  if (!hydrated) {
    return (
      <div className="sp">
        <div className="mut">Static posts · restoring drafts…</div>
        <h1>{who}</h1>
        <div className="slot">Loading…</div>
      </div>
    )
  }

  const planOk = !!(bag.kind && bag.idea.trim())
  const createReady = !!(bag.socialPostId && bag.imageUrl && bag.brief.caption.trim())
    || (bag.createMode === 'designer' && bag.imageUrl && bag.brief.caption.trim())

  return (
    <div className="sp">
      <div className="mut">
        Static posts · stage {bag.step + 1}/{STEPS.length}
        {library.savedAt ? ` · saved ${new Date(library.savedAt).toLocaleTimeString()}` : ''}
      </div>
      {setupCue ? (
        <div className="slot" style={{ marginBottom: 12 }}>
          <b>Connected — create a post</b>
          <p className="mut" style={{ margin: '6px 0 0' }}>
            Plan → Create → Publish to Instagram or Facebook to demonstrate posting permissions.
          </p>
          <button type="button" className="btn" style={{ marginTop: 8 }} onClick={() => setSetupCue(false)}>
            Dismiss
          </button>
        </div>
      ) : null}
      <div className="row" style={{ alignItems: 'flex-end', marginBottom: 10 }}>
        <h1 className="g" style={{ margin: 0 }}>{who}</h1>
        <button type="button" className="btn pri" onClick={createPiece}>+ New post</button>
      </div>

      <div className="video-switcher" role="tablist" aria-label="Post drafts">
        {library.pieces.map((p) => {
          const on = p.id === library.activeId
          const stage = STEPS[Math.min(p.step || 0, STEPS.length - 1)]?.[0] || 'Plan'
          const n = Math.min((p.step || 0) + 1, STEPS.length)
          return (
            <div key={p.id} className={`video-tab${on ? ' on' : ''}`}>
              <button type="button" role="tab" aria-selected={on} className="video-tab-main" onClick={() => selectPiece(p.id)}>
                <em>{n}/{STEPS.length} {stage}</em>
                <b>{pieceTitle(p)}</b>
              </button>
            </div>
          )
        })}
      </div>

      <div className="steps">
        {STEPS.map((s, i) => (
          <button
            key={s[0]}
            type="button"
            className={i === bag.step ? 'cur' : i < bag.step ? 'done' : ''}
            disabled={i > bag.max}
            onClick={() => goStep(i, redraw)}
          >
            <b>{i + 1}. {s[0]}</b><span>{s[1]}</span>
          </button>
        ))}
      </div>

      {bag.designerNote ? <div className="box"><p style={{ margin: 0 }}>{bag.designerNote}</p></div> : null}

      {bag.step === 0 && (
        <div className="cols">
          <div className="box w">
            <div className="row" style={{ alignItems: 'flex-start', marginBottom: 8 }}>
              <div className="g">
                <h3>Plan the post</h3>
                <div className="mut" style={{ marginTop: 6 }}>
                  Say what it’s about. Optionally match the look of a post that already worked.
                </div>
              </div>
              <button type="button" className="btn pri" disabled={!planOk} onClick={() => goStep(1, redraw)}>
                Add resources
              </button>
            </div>

            <label>Post type</label>
            <div className="kinds">
              {KINDS.map(([id, label]) => (
                <button key={id} type="button" className={`kind${bag.kind === id ? ' on' : ''}`} onClick={() => { bag.kind = id; redraw() }}>{label}</button>
              ))}
            </div>

            <label>Language</label>
            <div className="kinds">
              {LANGS.map(([id, label]) => (
                <button key={id} type="button" className={`kind${bag.language === id ? ' on' : ''}`} onClick={() => { bag.language = id; redraw() }}>{label}</button>
              ))}
            </div>

            <label>{bag.similarPosts?.length ? 'New topic (keep those posts’ style)' : 'What is this post about?'}</label>
            <div className="mut" style={{ marginBottom: 8 }}>Pick an idea, or write your own below.</div>
            <div className="idea-picks">
              {(topicIdeas.length ? topicIdeas : (FALLBACK_IDEAS[bag.kind] || FALLBACK_IDEAS.other)).map((idea) => {
                const on = bag.idea.trim() === idea
                return (
                  <button
                    key={idea}
                    type="button"
                    className={`idea-pick${on ? ' on' : ''}`}
                    onClick={() => { bag.idea = idea; redraw() }}
                  >
                    {idea}
                  </button>
                )
              })}
            </div>
            <textarea
              placeholder={bag.similarPosts?.length
                ? 'Or type your own: same style, but about…'
                : 'Or type your own idea…'}
              value={bag.idea}
              onChange={(e) => { bag.idea = e.target.value; redraw() }}
            />

            <label>Like previous posts? (optional)</label>
            <div className="mut" style={{ marginBottom: 8 }}>
              Select one or more for style — your topic above is the new message.
              {bag.similarPosts?.length ? ` · ${bag.similarPosts.length} selected` : ''}
            </div>
            {pastLoading ? <div className="slot">Loading your Instagram posts…</div> : null}
            {pastError ? <div className="slot">{pastError}</div> : null}
            {!pastLoading && !pastError && !pastPosts.length ? (
              <div className="slot">No past posts yet — write a fresh idea above.</div>
            ) : null}
            {pastPosts.length ? (
              <div className="past-grid">
                {pastPosts.map((p) => {
                  const on = (bag.similarPosts || []).some((s) => s.id === p.id)
                  return (
                    <button
                      key={p.id}
                      type="button"
                      className={`past-card${on ? ' on' : ''}`}
                      onClick={() => pickSimilar(p)}
                    >
                      <span className="past-thumb" style={p.thumb ? { backgroundImage: `url(${p.thumb})` } : undefined} />
                      <span className="past-cap">{p.caption ? p.caption.slice(0, 90) : 'Untitled post'}{p.caption.length > 90 ? '…' : ''}</span>
                    </button>
                  )
                })}
              </div>
            ) : null}
            {bag.similarPosts?.length ? (
              <button type="button" className="btn" style={{ marginBottom: 10 }} onClick={() => { bag.similarPosts = []; redraw() }}>
                Clear style references
              </button>
            ) : null}
          </div>
          <div className="box">
            <h3>Next</h3>
            <p className="mut">Add any images you already have, then generate with AI or send to the designer.</p>
            {bag.similarPosts?.length ? (
              <p className="mut" style={{ marginTop: 10 }}>
                Style from {bag.similarPosts.length} past post{bag.similarPosts.length === 1 ? '' : 's'}.
              </p>
            ) : null}
          </div>
        </div>
      )}

      {bag.step === 1 && (
        <div className="cols">
          <div className="box w">
            <h3>Resources</h3>
            <div className="mut">Clinic stills, scans, logos — anything the post should use.</div>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              hidden
              onChange={(e) => { uploadFiles(e.target.files); e.target.value = '' }}
            />
            <button type="button" className="btn" disabled={!!bag.busy} onClick={() => fileRef.current?.click()}>
              {bag.busy === 'upload' ? 'Uploading…' : '+ Add images'}
            </button>
            <div className="imgs">
              {bag.imgs.map((url, i) => (
                <div key={`${url}-${i}`} className="img" style={{ backgroundImage: `url(${assetUrl(url)})` }}>
                  <button type="button" onClick={() => { bag.imgs.splice(i, 1); redraw() }}>×</button>
                </div>
              ))}
            </div>
            {!bag.imgs.length ? <div className="slot">Optional — AI can still use your Instagram style references.</div> : null}
            <Nav back={() => goStep(0, redraw)} next={() => goStep(2, redraw)} label="Create post" ok={planOk} />
          </div>
          <div className="box">
            <h3>Tip</h3>
            <p className="mut">Uploaded images guide the look. You can also skip and generate from idea alone if Instagram is connected.</p>
          </div>
        </div>
      )}

      {bag.step === 2 && (
        <div className="cols">
          <div>
            {!bag.createMode || (!bag.imageUrl && bag.createMode !== 'designer') ? (
              <div className="box w">
                <h3>Create</h3>
                <div className="mut" style={{ marginBottom: 12 }}>Generate with AI, or ask the designer to make it.</div>
                <button type="button" className={`choice${bag.createMode === 'ai' ? ' on' : ''}`} disabled={!!bag.busy} onClick={() => generateAi()}>
                  <b>{bag.busy === 'ai' ? 'Generating…' : 'Generate with AI'}</b>
                  <span>Writes the caption and creates the artwork from your idea{bag.imgs.length || bag.similarPosts?.length ? ' and style images' : ''}.</span>
                </button>
                <button type="button" className={`choice${bag.createMode === 'designer' ? ' on' : ''}`} disabled={!!bag.busy} onClick={requestDesigner}>
                  <b>Request designer</b>
                  <span>Skip AI art. Upload the final design when ready, then publish or schedule.</span>
                </button>
                <Nav back={() => goStep(1, redraw)} />
              </div>
            ) : null}

            {(bag.imageUrl || bag.createMode === 'designer') ? (
              <div className="box w">
                <h3>{bag.createMode === 'designer' ? 'Designer artwork' : 'AI draft'}</h3>
                {bag.imageUrl ? (
                  <div className="preview" style={{ backgroundImage: `url(${assetUrl(bag.imageUrl)})` }} />
                ) : (
                  <div className="preview empty">Upload final artwork</div>
                )}
                {bag.createMode === 'designer' ? (
                  <>
                    <input
                      type="file"
                      accept="image/*"
                      style={{ marginTop: 10 }}
                      onChange={async (e) => {
                        const file = e.target.files?.[0]
                        e.target.value = ''
                        if (!file) return
                        bag.busy = 'upload'
                        redraw({ skipPersist: true })
                        try {
                          const res = await api.uploadInstagramMedia(token, clientId, file)
                          if (res?.url) bag.imageUrl = res.url
                        } catch (err) {
                          bag.designerNote = err?.message || 'Upload failed.'
                        }
                        bag.busy = ''
                        redraw()
                      }}
                    />
                    {!bag.brief.caption ? (
                      <textarea
                        style={{ marginTop: 10 }}
                        placeholder="Write the caption…"
                        value={bag.brief.caption}
                        onChange={(e) => { bag.brief.caption = e.target.value; redraw() }}
                      />
                    ) : null}
                  </>
                ) : null}
                <label>Headline</label>
                <input value={bag.brief.headline} onChange={(e) => { bag.brief.headline = e.target.value; redraw() }} />
                <label>Caption</label>
                <textarea rows={5} value={bag.brief.caption} onChange={(e) => { bag.brief.caption = e.target.value; redraw() }} />
                {bag.createMode === 'ai' ? (
                  <>
                    <label>Ask AI to change</label>
                    <textarea
                      rows={3}
                      placeholder="e.g. Shorter headline, add a CTA, warmer colors, less text on image…"
                      value={bag.refinePrompt || ''}
                      disabled={!!bag.busy}
                      onChange={(e) => { bag.refinePrompt = e.target.value; redraw({ skipPersist: true }) }}
                    />
                    <div className="row" style={{ marginTop: 8, gap: 8 }}>
                      <button
                        type="button"
                        className="btn pri"
                        disabled={!!bag.busy || !String(bag.refinePrompt || '').trim()}
                        onClick={() => generateAi({ refine: true })}
                      >
                        {bag.busy === 'refine' ? 'Updating…' : 'Ask AI to change'}
                      </button>
                      <button type="button" className="btn" disabled={!!bag.busy} onClick={() => generateAi()}>
                        {bag.busy === 'ai' ? 'Generating…' : 'Regenerate from scratch'}
                      </button>
                    </div>
                    <p className="mut">Edit headline/caption yourself anytime, or describe a change and let AI revise the artwork + copy.</p>
                  </>
                ) : null}
                <div className="row" style={{ marginTop: 12 }}>
                  {bag.createMode === 'designer' ? (
                    <button type="button" className="btn" disabled={!!bag.busy || !bag.imageUrl || !bag.brief.caption.trim()} onClick={saveDesignerDraft}>
                      {bag.busy === 'save' ? 'Saving…' : 'Save draft'}
                    </button>
                  ) : null}
                  <button type="button" className="btn" onClick={() => { bag.createMode = ''; bag.imageUrl = ''; bag.socialPostId = ''; bag.refinePrompt = ''; redraw() }}>Choose again</button>
                </div>
                <Nav
                  back={() => goStep(1, redraw)}
                  next={async () => {
                    if (bag.createMode === 'designer' && !bag.socialPostId) await saveDesignerDraft()
                    if (bag.createMode === 'designer' && !bag.socialPostId) return
                    goStep(3, redraw)
                  }}
                  label="Publish"
                  ok={createReady}
                />
              </div>
            ) : null}
          </div>
          <div className="box">
            <h3>Brief</h3>
            <p><b>{KINDS.find(([id]) => id === bag.kind)?.[1] || bag.kind}</b> · {LANGS.find(([id]) => id === bag.language)?.[1]}</p>
            <p className="mut">{bag.idea || '—'}</p>
            {bag.similarPosts?.length ? (
              <p className="mut">Styled like {bag.similarPosts.length} past post{bag.similarPosts.length === 1 ? '' : 's'}</p>
            ) : null}
            <p className="mut">{bag.imgs.length} image{bag.imgs.length === 1 ? '' : 's'} attached</p>
          </div>
        </div>
      )}

      {bag.step === 3 && (
        bag.done ? (
          <div className="wait">
            <h2>{bag.done === 'now' ? 'Published to Meta' : 'Scheduled on Meta'}</h2>
            <p className="mut">
              {bag.done === 'now'
                ? 'The post is live on the selected channels.'
                : `Queued for ${String(bag.schedTime || '').replace('T', ' ')}. Change the time anytime in Calendar.`}
            </p>
            {bag.instagramPermalink ? (
              <p><a href={bag.instagramPermalink} target="_blank" rel="noreferrer">Open on Instagram</a></p>
            ) : null}
            {bag.facebookPermalink ? (
              <p><a href={bag.facebookPermalink} target="_blank" rel="noreferrer">Open on Facebook</a></p>
            ) : null}
            <div className="row" style={{ justifyContent: 'center', marginTop: 14 }}>
              <Link className="btn" to={`/clients/${clientId}/social/schedule`}>Open Calendar</Link>
              <button type="button" className="btn pri" onClick={createPiece}>New post</button>
            </div>
          </div>
        ) : (
          <div className="cols">
            <div className="box w">
              <h3>Review & send</h3>
              {bag.imageUrl ? <div className="preview" style={{ backgroundImage: `url(${assetUrl(bag.imageUrl)})` }} /> : null}
              <label>Caption</label>
              <textarea rows={5} value={bag.brief.caption} onChange={(e) => { bag.brief.caption = e.target.value; redraw() }} />
              <Nav back={() => goStep(2, redraw)} />
            </div>
            <div className="box">
              <h3>Where and when</h3>
              {conn.loading ? <p className="mut">Checking connections…</p> : null}
              {['Instagram', 'Facebook'].map((c) => (
                <div key={c} className="plat" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                  <label style={{ display: 'flex', gap: 8, alignItems: 'center', margin: 0 }}>
                    <input
                      type="checkbox"
                      style={{ width: 'auto' }}
                      disabled={!conn[c] || !!bag.busy}
                      checked={!!bag.targets[c] && !!conn[c]}
                      onChange={(e) => { bag.targets[c] = e.target.checked; redraw() }}
                    />
                    {c}
                  </label>
                  {conn[c] ? (
                    <span className="mut">
                      Connected
                      {c === 'Instagram' && conn.InstagramUsername ? ` · @${conn.InstagramUsername}` : ''}
                      {c === 'Facebook' && conn.FacebookPage ? ` · ${conn.FacebookPage}` : ''}
                    </span>
                  ) : (
                    <Link className="btn" to={`/clients/${clientId}/profile/connections/${c.toLowerCase()}`}>
                      Connect {c}
                    </Link>
                  )}
                </div>
              ))}
              <label>Schedule time (IST)</label>
              <input
                type="datetime-local"
                value={bag.schedTime || defaultSchedTime()}
                disabled={!!bag.busy}
                onChange={(e) => { bag.schedTime = e.target.value; redraw() }}
              />
              <p className="mut" style={{ marginTop: 6 }}>{IST_SCHEDULE_HINT}</p>
              {bag.designerNote ? <p style={{ color: '#991b1b', marginTop: 10, fontSize: 13 }}>{bag.designerNote}</p> : null}
              <div className="row" style={{ marginTop: 14 }}>
                <button
                  type="button"
                  className="btn pri"
                  style={{ flex: 1 }}
                  disabled={!!bag.busy || !bag.socialPostId || !selectedTargets().length}
                  onClick={publishNow}
                >
                  {bag.busy === 'publish' ? 'Publishing…' : 'Publish now'}
                </button>
                <button
                  type="button"
                  className="btn"
                  style={{ flex: 1 }}
                  disabled={!!bag.busy || !bag.socialPostId || !selectedTargets().length}
                  onClick={schedulePost}
                >
                  {bag.busy === 'sched' ? 'Scheduling…' : 'Schedule'}
                </button>
              </div>
              {!bag.socialPostId ? <p className="mut">Save or generate the draft in Create first.</p> : null}
              {!conn.loading && !conn.Instagram && !conn.Facebook ? (
                <p className="mut">Connect Instagram or a Facebook Page in Connections before publishing.</p>
              ) : null}
            </div>
          </div>
        )
      )}
    </div>
  )
}
