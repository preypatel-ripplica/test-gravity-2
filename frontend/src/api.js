/** API base: local http://localhost:8000, production https://api.xyz */
const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

function url(path) {
  return `${API_URL}${path}`
}

async function parseError(response) {
  const rawText = await response.text().catch(() => '')
  let err = {}
  try {
    err = rawText ? JSON.parse(rawText) : {}
  } catch {
    if (rawText.trim()) return `HTTP ${response.status}: ${rawText.slice(0, 2000)}`
  }
  const detail = err.detail
  if (typeof detail === 'string' && detail.trim()) return `HTTP ${response.status}: ${detail}`
  if (Array.isArray(detail)) {
    const joined = detail
      .map((item) => item?.msg || item?.message || (typeof item === 'string' ? item : JSON.stringify(item)))
      .filter(Boolean)
      .join(' ')
    if (joined) return `HTTP ${response.status}: ${joined}`
  }
  if (detail && typeof detail === 'object') {
    const nested = detail.msg || detail.message || detail.error || JSON.stringify(detail)
    if (nested) return `HTTP ${response.status}: ${nested}`
  }
  if (err.message) return `HTTP ${response.status}: ${err.message}`
  if (rawText.trim()) return `HTTP ${response.status}: ${rawText.slice(0, 2000)}`
  return `HTTP ${response.status} ${response.statusText || ''}`.trim()
}

function networkErrorMessage(err, path) {
  const raw = err?.message || String(err)
  const cause = err?.cause ? ` | cause: ${err.cause?.message || err.cause}` : ''
  return `Network error on POST ${path}: ${err?.name || 'Error'}: ${raw}${cause}`
}

export function isAuthExpiredError(error) {
  if (!error) return false
  const message = String(error.message || '')
  // Session-ending ONLY for missing token or real clock expiry.
  // Do NOT match the legacy umbrella "Token is invalid or expired" — that
  // string is also used for signature mismatches, and wiping localStorage on
  // those is why Plug kept forcing re-login (Ripplica keeps the token).
  if (/Authentication token has expired/i.test(message)) return true
  if (/Token is missing/i.test(message) && !/invalid/i.test(message)) return true
  return false
}

/** True for any 401 auth failure (expired or invalid). Use for UI, not logout. */
export function isAuthFailureError(error) {
  if (!error) return false
  if (error.status === 401) return true
  if (error.name === 'AuthExpiredError') return true
  const message = String(error.message || '')
  return /token is missing|token is invalid|token has expired|authentication token/i.test(
    message,
  )
}

export async function apiFetch(path, { token, body, form, formData, timeoutMs } = {}) {
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`

  let payload
  if (formData) {
    // Do NOT set Content-Type for FormData; browser sets it with boundary
    payload = formData
  } else if (form) {
    headers['Content-Type'] = 'application/x-www-form-urlencoded'
    payload = form
  } else {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body ?? {})
  }

  const controller = typeof timeoutMs === 'number' && timeoutMs > 0 ? new AbortController() : null
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null
  let response
  try {
    response = await fetch(url(path), {
      method: 'POST',
      headers,
      body: payload,
      signal: controller?.signal,
    })
  } catch (err) {
    if (err?.name === 'AbortError') {
      const timeoutErr = new Error(`Request timed out on POST ${path}${timeoutMs ? ` after ${timeoutMs}ms` : ''}`)
      timeoutErr.name = 'TimeoutError'
      throw timeoutErr
    }
    throw new Error(networkErrorMessage(err, path))
  } finally {
    if (timer) clearTimeout(timer)
  }
  if (!response.ok) {
    const error = new Error(await parseError(response))
    error.status = response.status
    if (response.status === 401) error.name = 'AuthExpiredError'
    throw error
  }
  if (response.status === 204) return null
  return response.json()
}

/** POST that streams newline JSON: {event:stage|progress} lines, then {event:done,result}. */
export async function apiFetchProgress(path, { token, body, onStage, onProgress } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let response
  try {
    response = await fetch(url(path), {
      method: 'POST',
      headers,
      body: JSON.stringify(body ?? {}),
    })
  } catch (err) {
    throw new Error(networkErrorMessage(err, path))
  }
  if (!response.ok) {
    throw new Error(await parseError(response))
  }
  if (!response.body) {
    return response.json()
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  let result = null

  function handleEvent(event) {
    if (event.event === 'stage' && event.stage) onStage?.(event.stage)
    if (event.event === 'progress' && Number.isFinite(Number(event.percent))) {
      onProgress?.(Math.max(0, Math.min(100, Math.round(Number(event.percent)))))
    }
    if (event.event === 'done') result = event.result
    if (event.event === 'error') throw new Error(event.detail || JSON.stringify(event) || 'Publish failed')
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let nl = buf.indexOf('\n')
    while (nl >= 0) {
      const line = buf.slice(0, nl).trim()
      buf = buf.slice(nl + 1)
      nl = buf.indexOf('\n')
      if (!line) continue
      let event
      try {
        event = JSON.parse(line)
      } catch (err) {
        throw new Error(`Publish stream was not JSON on ${path}: ${err.message}. Line: ${line.slice(0, 500)}`)
      }
      handleEvent(event)
    }
  }
  const tail = buf.trim()
  if (tail) {
    let event
    try {
      event = JSON.parse(tail)
    } catch (err) {
      throw new Error(`Publish stream was not JSON on ${path}: ${err.message}. Line: ${tail.slice(0, 500)}`)
    }
    handleEvent(event)
  }
  if (!result) throw new Error('Publish ended before it finished')
  return result
}

function isMp3Buffer(buffer) {
  if (!buffer || buffer.byteLength < 2) return false
  const head = new Uint8Array(buffer, 0, Math.min(3, buffer.byteLength))
  // ID3 tag or MPEG frame sync
  if (head[0] === 0x49 && head[1] === 0x44 && head[2] === 0x33) return true
  return head[0] === 0xff && (head[1] & 0xe0) === 0xe0
}

/**
 * Fetch narration as a stream. Calls onStart as soon as headers arrive,
 * onChunk for each audio chunk, then resolves with the full blob.
 */
async function apiFetchNarrationStream(path, { token, body, onStart, onChunk } = {}) {
  const headers = {
    Authorization: `Bearer ${token}`,
    'Content-Type': 'application/json',
  }
  const response = await fetch(url(path), {
    method: 'POST',
    headers,
    body: JSON.stringify(body ?? {}),
  })
  if (!response.ok) {
    throw new Error(await parseError(response))
  }
  const cached = response.headers.get('X-Narration-Cached') === '1'
  onStart?.({ cached, response })

  if (!response.body) {
    const buffer = await response.arrayBuffer()
    if (!isMp3Buffer(buffer)) {
      throw new Error('Narration did not return playable audio')
    }
    const chunk = new Uint8Array(buffer)
    onChunk?.(chunk)
    return {
      blob: new Blob([buffer], { type: 'audio/mpeg' }),
      cached,
    }
  }

  const reader = response.body.getReader()
  const parts = []
  let total = 0
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    if (!value?.byteLength) continue
    parts.push(value)
    total += value.byteLength
    onChunk?.(value)
  }
  if (total < 256) {
    throw new Error('Narration audio was empty')
  }
  const buffer = new Uint8Array(total)
  let offset = 0
  for (const part of parts) {
    buffer.set(part, offset)
    offset += part.byteLength
  }
  if (!isMp3Buffer(buffer.buffer)) {
    throw new Error('Narration did not return playable audio')
  }
  return {
    blob: new Blob([buffer], { type: 'audio/mpeg' }),
    cached,
  }
}

/**
 * Progressive MP3 playback via MediaSource (best-effort).
 * OpenAI returns raw ADTS MP3; MSE often fails mid-stream in Chromium,
 * so callers must always finish on a blob: URL for reliable playback.
 */
export function createStreamingMp3Player(audioEl) {
  const mime = 'audio/mpeg'
  const canStream =
    typeof MediaSource !== 'undefined' &&
    MediaSource.isTypeSupported?.(mime) &&
    audioEl

  if (!canStream) {
    return {
      supported: false,
      failed: false,
      append() {},
      async end() {},
      objectUrl: null,
      destroy() {},
    }
  }

  const mediaSource = new MediaSource()
  const objectUrl = URL.createObjectURL(mediaSource)
  // Do not set audioEl.src here — React owns src via state.

  let sourceBuffer = null
  let closed = false
  let failed = false
  const queue = []
  let pumping = false
  let endRequested = false
  let openPromiseResolve
  let openPromiseReject
  const openPromise = new Promise((resolve, reject) => {
    openPromiseResolve = resolve
    openPromiseReject = reject
  })

  mediaSource.addEventListener(
    'sourceopen',
    () => {
      try {
        sourceBuffer = mediaSource.addSourceBuffer(mime)
        sourceBuffer.mode = 'sequence'
        openPromiseResolve()
        void pump()
      } catch (err) {
        failed = true
        openPromiseReject(err)
      }
    },
    { once: true },
  )
  mediaSource.addEventListener(
    'error',
    () => {
      failed = true
      openPromiseReject(new Error('MediaSource failed'))
    },
    { once: true },
  )

  async function pump() {
    if (pumping || closed || failed) return
    pumping = true
    try {
      await openPromise
      while (!closed && !failed && sourceBuffer && queue.length > 0) {
        if (sourceBuffer.updating) {
          await new Promise((resolve) => {
            sourceBuffer.addEventListener('updateend', resolve, { once: true })
          })
          continue
        }
        const chunk = queue.shift()
        try {
          sourceBuffer.appendBuffer(chunk)
        } catch {
          failed = true
          queue.length = 0
          break
        }
        try {
          await new Promise((resolve, reject) => {
            const onEnd = () => {
              sourceBuffer.removeEventListener('error', onErr)
              resolve()
            }
            const onErr = () => {
              sourceBuffer.removeEventListener('updateend', onEnd)
              reject(new Error('SourceBuffer append failed'))
            }
            sourceBuffer.addEventListener('updateend', onEnd, { once: true })
            sourceBuffer.addEventListener('error', onErr, { once: true })
          })
        } catch {
          failed = true
          queue.length = 0
          break
        }
      }
      if (
        endRequested &&
        !closed &&
        !failed &&
        sourceBuffer &&
        !sourceBuffer.updating &&
        queue.length === 0 &&
        mediaSource.readyState === 'open'
      ) {
        try {
          mediaSource.endOfStream()
        } catch {
          failed = true
        }
      }
    } catch {
      failed = true
      queue.length = 0
    } finally {
      pumping = false
      if (!closed && !failed && queue.length > 0) void pump()
    }
  }

  return {
    supported: true,
    get failed() {
      return failed
    },
    objectUrl,
    append(chunk) {
      if (closed || failed || !chunk?.byteLength) return
      // Copy so the underlying fetch ArrayBuffer can be reused/released safely
      const copy = new Uint8Array(chunk.byteLength)
      copy.set(chunk instanceof Uint8Array ? chunk : new Uint8Array(chunk))
      queue.push(copy)
      void pump()
    },
    async end() {
      endRequested = true
      await openPromise.catch(() => {
        failed = true
      })
      if (!failed) await pump()
      if (sourceBuffer?.updating) {
        await new Promise((resolve) => {
          sourceBuffer.addEventListener('updateend', resolve, { once: true })
        })
      }
      if (!closed && !failed && mediaSource.readyState === 'open' && queue.length === 0) {
        try {
          mediaSource.endOfStream()
        } catch {
          failed = true
        }
      }
    },
    destroy() {
      closed = true
      queue.length = 0
      try {
        if (mediaSource.readyState === 'open') mediaSource.endOfStream()
      } catch {
        /* ignore */
      }
      try {
        URL.revokeObjectURL(objectUrl)
      } catch {
        /* ignore */
      }
    },
  }
}

async function apiFetchBlob(path, { token, body } = {}) {
  return apiFetchNarrationStream(path, { token, body })
}

const MAX_VIDEO_BYTES = 5 * 1024 * 1024 * 1024

function xhrResult(xhr) {
  let data = {}
  try {
    data = xhr.responseText ? JSON.parse(xhr.responseText) : {}
  } catch {
    data = {}
  }
  if (xhr.status >= 200 && xhr.status < 300) return data
  const detail = data.detail || data.message || xhr.statusText || 'Upload failed'
  throw new Error(typeof detail === 'string' ? `HTTP ${xhr.status}: ${detail}` : `HTTP ${xhr.status}: Upload failed`)
}

function postJson(path, token, body) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url(path))
    xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.setRequestHeader('Content-Type', 'application/json')
    xhr.onload = () => {
      try {
        resolve(xhrResult(xhr))
      } catch (err) {
        reject(err)
      }
    }
    xhr.onerror = () => reject(new Error('Upload failed'))
    xhr.send(JSON.stringify(body))
  })
}

function putFile(sessionUrl, file, contentType, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', sessionUrl)
    xhr.setRequestHeader('Content-Type', contentType || file.type || 'application/octet-stream')
    const last = Math.max(0, file.size - 1)
    xhr.setRequestHeader('Content-Range', `bytes 0-${last}/${file.size}`)
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.min(99, Math.round((event.loaded * 100) / event.total)))
      }
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve()
      else reject(new Error(`Storage upload failed (${xhr.status})`))
    }
    xhr.onerror = () => reject(new Error('Storage upload failed'))
    xhr.send(file)
  })
}

function postFile(path, token, formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url(path))
    xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.timeout = 10_800_000
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.min(99, Math.round((event.loaded * 100) / event.total)))
      }
    }
    xhr.onload = () => {
      try {
        resolve(xhrResult(xhr))
      } catch (err) {
        reject(err)
      }
    }
    xhr.onerror = () => reject(new Error('Upload failed'))
    xhr.ontimeout = () => reject(new Error('Upload timed out'))
    xhr.send(formData)
  })
}

async function uploadTrackerFile(token, fields, file, onProgress) {
  const target = fields.target || 'pending'
  const isVideo = target === 'video_url' || String(file?.type || '').startsWith('video/')
  if (isVideo && file.size > MAX_VIDEO_BYTES) {
    throw new Error('File is larger than 5 GB.')
  }
  if (isVideo) {
    let sent = false
    try {
      const started = await postJson('/weekly.tracker.file.upload.start', token, {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
        filename: file.name || 'video.mp4',
        content_type: file.type || 'video/mp4',
        size: file.size,
      })
      await putFile(started.session_url, file, started.content_type || file.type, onProgress)
      sent = true
      onProgress?.(100)
      return await postJson('/weekly.tracker.file.upload.finish', token, {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
        stored_name: started.stored_name,
        filename: file.name || 'video.mp4',
        content_type: started.content_type || file.type || 'video/mp4',
        size: file.size,
      })
    } catch (err) {
      if (sent || String(err?.message || '').includes('larger than')) throw err
    }
  }
  const formData = new FormData()
  formData.append('client_id', fields.clientId)
  formData.append('year', String(fields.year))
  formData.append('month', String(fields.month))
  formData.append('week', String(fields.week))
  formData.append('card_id', fields.cardId)
  formData.append('target', target)
  formData.append('language', fields.language || 'all')
  formData.append('text', fields.text || '')
  formData.append('file', file)
  const result = await postFile('/weekly.tracker.file.upload', token, formData, onProgress)
  onProgress?.(100)
  return result
}

export const api = {
  login: async (username, password) => {
    // Beacon uses email + JSON; TG UI still passes the field as "username".
    const data = await apiFetch('/auth.login', {
      body: { email: username, password },
    })
    return {
      ...data,
      access_token: data.access_token || data.token,
    }
  },
  me: (token) => apiFetch('/auth.me', { token, timeoutMs: 12000 }),
  signup: (body) => apiFetch('/auth.signup', { body }),
  verifyEmail: (token) => apiFetch('/auth.verify-email', { body: { token } }),
  resendVerification: (email) => apiFetch('/auth.resend-verification', { body: { email } }),
  finishGoogleSignup: (code) => apiFetch('/auth.google.finish', { body: { code } }),
  finishSetup: (token) => apiFetch('/auth.setup.finish', { token, body: {} }),
  requestDataDeletion: (email, note) =>
    apiFetch('/privacy.deletion-request', { body: { email, note } }),
  metaDataDeletionStatus: (code) =>
    apiFetch('/social.meta.data-deletion.status', { body: { code } }),

  listClients: (token) => apiFetch('/client.list', { token }),
  createClient: (token, name) => apiFetch('/client.create', { token, body: { name } }),
  updateClient: (token, clientId, fields) =>
    apiFetch('/client.update', { token, body: { client_id: clientId, ...fields } }),
  scrapeClientProfile: (token, clientId, fields = {}) =>
    apiFetch('/client.scrape-profile', {
      token,
      body: { client_id: clientId, ...fields },
    }),
  refreshClientTopics: (token, clientId, fields = {}) =>
    apiFetch('/client.refresh-topics', {
      token,
      body: { client_id: clientId, ...fields },
    }),
  exportClientTopicsPdf: async (token, clientId, { topics } = {}) => {
    const response = await fetch(url('/client.export-topics-pdf'), {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ client_id: clientId, topics }),
    })
    if (!response.ok) throw new Error(await parseError(response))
    const blob = await response.blob()
    const disposition = response.headers.get('Content-Disposition') || ''
    const match = disposition.match(/filename="([^"]+)"/)
    return { blob, filename: match?.[1] || 'topics.pdf' }
  },
  analyzeClientTrends: (token, clientId, { force = false } = {}) => {
    console.log('[trends:api] analyzeClientTrends', { clientId, force })
    return apiFetch('/client.analyze-trends', {
      token,
      body: { client_id: clientId, force },
    }).then((data) => {
      console.log('[trends:api] response', {
        scored: data?.scored,
        api_tasks: data?.api_tasks,
        total_cost: data?.total_cost,
        skipped_cached: data?.skipped_cached,
        error: data?.error,
      })
      return data
    })
  },
  saveClientRecommendations: (token, clientId) =>
    apiFetch('/client.save-recommendations', {
      token,
      body: { client_id: clientId },
    }),
  getContentPlan: (token, clientId) =>
    apiFetch('/client.content-plan.get', {
      token,
      body: { client_id: clientId },
    }),
  mapContentPlan: (token, clientId, { force = true } = {}) =>
    apiFetch('/client.content-plan.map', {
      token,
      body: { client_id: clientId, force },
    }),
  generateContentPlan: (token, clientId, { count = 5, forceRemap = false } = {}) =>
    apiFetch('/client.content-plan.generate', {
      token,
      body: {
        client_id: clientId,
        count,
        force_remap: forceRemap,
      },
    }),
  regenerateContentPlan: (
    token,
    clientId,
    { count, userPrompt, forceRemap = false } = {},
  ) =>
    apiFetch('/client.content-plan.regenerate', {
      token,
      body: {
        client_id: clientId,
        count,
        user_prompt: userPrompt,
        force_remap: forceRemap,
      },
    }),
  generateContentScripts: (token, clientId, example1, example2) =>
    apiFetch('/client.content-plan.generate-scripts', {
      token,
      body: { client_id: clientId, example1, example2 },
    }),
  getExampleScripts: (token, clientId) =>
    apiFetch('/client.example-scripts.get', {
      token,
      body: { client_id: clientId },
    }),
  saveExampleScripts: (token, clientId, scripts) =>
    apiFetch('/client.example-scripts.save', {
      token,
      body: { client_id: clientId, scripts },
    }),
  brainstormPiece: (token, clientId, { sparks, evidence, note, language } = {}) =>
    apiFetch('/client.piece.brainstorm', {
      token,
      body: {
        client_id: clientId,
        sparks: sparks || {},
        evidence: evidence || [],
        note: note || '',
        language: language || 'english',
      },
    }),
  suggestPiece: (token, clientId, { cluster, videoType, format, opening, evidence, note, language } = {}) =>
    apiFetch('/client.piece.suggest', {
      token,
      body: {
        client_id: clientId,
        cluster,
        video_type: videoType,
        format,
        opening,
        evidence: evidence || [],
        note: note || '',
        language: language || 'english',
      },
    }),
  scriptPiece: (token, clientId, { cluster, videoType, format, opening, line, points, language } = {}) =>
    apiFetch('/client.piece.script', {
      token,
      body: {
        client_id: clientId,
        cluster,
        video_type: videoType,
        format,
        opening,
        line,
        points: points || [],
        language: language || 'english',
      },
    }),
  refinePiece: (token, clientId, { script, section, userPrompt, videoType, format, cluster, line, language } = {}) =>
    apiFetch('/client.piece.refine', {
      token,
      body: {
        client_id: clientId,
        script,
        section,
        user_prompt: userPrompt,
        video_type: videoType,
        format,
        cluster,
        line,
        language: language || 'english',
      },
    }),
  refineContentScript: (token, clientId, { itemId, userPrompt } = {}) =>
    apiFetch('/client.content-plan.refine-script', {
      token,
      body: {
        client_id: clientId,
        item_id: itemId,
        user_prompt: userPrompt,
      },
    }),
  updateContentScript: (token, clientId, { itemId, script } = {}) =>
    apiFetch('/client.content-plan.update-script', {
      token,
      body: {
        client_id: clientId,
        item_id: itemId,
        script,
      },
    }),
  generateYouTubeMetadata: (token, clientId, { itemIds, userPrompt, referenceVideoIds, languages, scriptOverride, topicId, topicTitle, format, allowUnreferencedThumbnail, localReferenceIds } = {}) =>
    apiFetch('/client.content-plan-generate-metadata', {
      token,
      body: {
        client_id: clientId,
        item_ids: itemIds || [],
        user_prompt: userPrompt,
        reference_video_ids: referenceVideoIds || [],
        languages: languages || ['hinglish'],
        allow_unreferenced_thumbnail: Boolean(allowUnreferencedThumbnail),
        local_reference_ids: localReferenceIds || [],
        ...(scriptOverride ? { script_override: scriptOverride } : {}),
        ...(format ? { format } : {}),
        ...(topicId ? { topic_id: topicId, topic_title: topicTitle || '' } : {}),
      },
    }),
  uploadThumbnailReference: (token, clientId, file) => {
    const formData = new FormData()
    formData.append('client_id', clientId)
    formData.append('file', file)
    return apiFetch('/client.thumbnail-reference.upload', { token, formData })
  },
  replaceYouTubeThumbnail: (token, clientId, { topicId, language, format, file } = {}) => {
    const formData = new FormData()
    formData.append('client_id', clientId)
    formData.append('topic_id', topicId)
    formData.append('language', language || 'hinglish')
    formData.append('format', format || 'Long')
    formData.append('file', file)
    return apiFetch('/client.content-video.replace-thumbnail', { token, formData })
  },
  updateYouTubeDescription: (token, clientId, { topicId, language, title, description, tags } = {}) =>
    apiFetch('/client.content-video.update-description', {
      token,
      body: {
        client_id: clientId,
        topic_id: topicId,
        language: language || 'hinglish',
        yt_title: title || '',
        yt_description: description || '',
        yt_tags: tags || [],
      },
    }),
  uploadLocalVideo: (token, clientId, file) => {
    const formData = new FormData()
    formData.append('client_id', clientId)
    formData.append('file', file)
    return apiFetch('/video.local.upload', { token, formData })
  },
  refineYouTubeMetadata: (token, clientId, { itemId, userPrompt, referenceVideoIds, language, topicId, topicTitle, format, localReferenceIds } = {}) =>
    apiFetch('/client.content-plan-refine-metadata', {
      token,
      body: {
        client_id: clientId,
        item_id: itemId || undefined,
        user_prompt: userPrompt,
        reference_video_ids: referenceVideoIds || [],
        local_reference_ids: localReferenceIds || [],
        language: language || 'hinglish',
        ...(format ? { format } : {}),
        ...(topicId ? { topic_id: topicId, topic_title: topicTitle || '' } : {}),
      },
    }),
  narrateContentScript: (
    token,
    clientId,
    { itemId, combined = false, force = false, onStart, onChunk } = {},
  ) =>
    apiFetchNarrationStream('/client.content-plan.narrate-script', {
      token,
      body: {
        client_id: clientId,
        item_id: itemId || null,
        combined,
        force,
      },
      onStart,
      onChunk,
    }),
  selectClient: (token, clientId) =>
    apiFetch('/client.select', { token, body: { client_id: clientId } }),
  deleteClient: (token, clientId) =>
    apiFetch('/client.delete', { token, body: { client_id: clientId } }),
  syncChannels: (token, clientId) =>
    apiFetch('/client.sync-channels', { token, body: { client_id: clientId } }),

  listChannels: (token, clientId) =>
    apiFetch('/channel.list', { token, body: { client_id: clientId } }),
  getChannel: (token, channelId, clientId) =>
    apiFetch('/channel.get', { token, body: { channel_id: channelId, client_id: clientId } }),
  selectChannel: (token, channelId, clientId) =>
    apiFetch('/channel.select', {
      token,
      body: { channel_id: channelId, client_id: clientId },
    }),
  deleteChannel: (token, channelId, clientId) =>
    apiFetch('/channel.disconnect', {
      token,
      body: { channel_id: channelId, client_id: clientId },
    }),
  setChannelLanguages: (token, clientId, payload) =>
    apiFetch('/channel.set-languages', {
      token,
      body: { client_id: clientId, ...payload },
    }),
  getPostingMix: (token, clientId) =>
    apiFetch('/client.posting-mix.get', { token, body: { client_id: clientId } }),
  savePostingMix: (token, clientId, mix) =>
    apiFetch('/client.posting-mix.save', {
      token,
      body: { client_id: clientId, ...mix },
    }),

  googleLogin: (token, clientId) =>
    apiFetch('/google.login', { token, body: { client_id: clientId } }),

  getInstagramConfig: (token, clientId) =>
    apiFetch('/social.instagram-config.get', { token, body: { client_id: clientId } }),
  saveInstagramConfig: (token, clientId, { app_id, app_secret }) =>
    apiFetch('/social.instagram-config.save', {
      token,
      body: { client_id: clientId, app_id, app_secret },
    }),
  createInstagramConnectUrl: (token, clientId, opts = {}) =>
    apiFetch('/social.instagram.connect-url', {
      token,
      body: {
        client_id: clientId,
        ...(opts.return_to ? { return_to: opts.return_to } : {}),
        ...(opts.setup_step != null ? { setup_step: opts.setup_step } : {}),
      },
    }),
  disconnectInstagram: (token, clientId) =>
    apiFetch('/social.instagram.disconnect', { token, body: { client_id: clientId } }),

  getFacebookConfig: (token, clientId) =>
    apiFetch('/social.facebook-config.get', { token, body: { client_id: clientId } }),
  saveFacebookConfig: (token, clientId, { app_id, app_secret }) =>
    apiFetch('/social.facebook-config.save', {
      token,
      body: { client_id: clientId, app_id, app_secret },
    }),
  createFacebookConnectUrl: (token, clientId, opts = {}) =>
    apiFetch('/social.facebook.connect-url', {
      token,
      body: {
        client_id: clientId,
        ...(opts.return_to ? { return_to: opts.return_to } : {}),
        ...(opts.setup_step != null ? { setup_step: opts.setup_step } : {}),
      },
    }),
  getFacebookPages: (token, clientId) =>
    apiFetch('/social.facebook.pages.get', { token, body: { client_id: clientId } }),
  selectFacebookPage: (token, clientId, page_id, page_name, page_access_token) =>
    apiFetch('/social.facebook.page.select', {
      token,
      body: { client_id: clientId, page_id, page_name, page_access_token },
    }),
  disconnectFacebook: (token, clientId) =>
    apiFetch('/social.facebook.disconnect', { token, body: { client_id: clientId } }),
  getInstagramMedia: (token, clientId, limit = 30, after = null) =>
    apiFetch('/social.instagram.media.get', { token, body: { client_id: clientId, limit, after } }),
  uploadInstagramMedia: (token, clientId, file) => {
    const formData = new FormData()
    formData.append('client_id', clientId)
    formData.append('file', file)
    return apiFetch('/social.instagram.media.upload', { token, formData })
  },
  getSocialPostSources: (token, clientId) =>
    apiFetch('/social.post-sources.get', { token, body: { client_id: clientId } }),
  pickSocialKeywords: (token, clientId, { count }) =>
    apiFetch('/social.keywords.pick', { token, body: { client_id: clientId, count } }),
  getSocialPostVersions: (token, clientId, fields) =>
    apiFetch('/social.posts.source.get', {
      token,
      body: { client_id: clientId, ...fields },
    }),
  generateSocialPostDraft: (token, clientId, fields) =>
    apiFetch('/social.post-draft.generate', {
      token,
      body: { client_id: clientId, ...fields },
    }),
  publishSocialPost: (token, clientId, postId, caption, targets = ['instagram'], week = {}) =>
    apiFetch('/social.post.publish', {
      token,
      body: {
        client_id: clientId,
        post_id: postId,
        caption,
        targets,
        year: week.year || undefined,
        month: week.month || undefined,
        week: week.week || undefined,
      },
    }),
  publishContentReel: (token, clientId, { caption, title, targets = ['instagram'], video_url, use_sample = true } = {}) =>
    apiFetch('/client.content.reel.publish', {
      token,
      body: {
        client_id: clientId,
        caption: caption || '',
        title: title || '',
        targets,
        use_sample,
        ...(video_url ? { video_url } : {}),
      },
    }),
  scheduleContentReel: (token, clientId, { caption, title, targets = ['instagram'], scheduled_at, video_url, use_sample = true } = {}) =>
    apiFetch('/client.content.reel.schedule', {
      token,
      body: {
        client_id: clientId,
        caption: caption || '',
        title: title || '',
        targets,
        scheduled_at,
        use_sample,
        ...(video_url ? { video_url } : {}),
      },
    }),
  randomContentSampleReel: (token, clientId) =>
    apiFetch('/client.content.sample-reel.random', {
      token,
      body: { client_id: clientId },
    }),
  selectSocialPost: (token, clientId, postId) =>
    apiFetch('/social.post.select', {
      token,
      body: { client_id: clientId, post_id: postId },
    }),
  deleteSocialPost: (token, clientId, postId) =>
    apiFetch('/social.post.delete', {
      token,
      body: { client_id: clientId, post_id: postId },
    }),

  listVideos: (token, clientId, channelId) =>
    apiFetch('/video.list', { token, body: { client_id: clientId, channel_id: channelId } }),
  syncVideos: (token, clientId, channelId) =>
    apiFetch('/video.sync', { token, body: { client_id: clientId, channel_id: channelId } }),
  updateVideo: (token, videoId, clientId, channelId, notes, metadataFields) =>
    apiFetch('/video.update', {
      token,
      body: {
        video_id: videoId,
        client_id: clientId,
        channel_id: channelId,
        notes,
        metadata_fields: metadataFields,
      },
    }),
  uploadToYouTube: (token, clientId, channelId, driveLink, title, description, tags, thumbnailUrl) =>
    apiFetch('/video.upload', {
      token,
      body: {
        client_id: clientId,
        channel_id: channelId,
        drive_link: driveLink,
        title,
        description,
        tags,
        thumbnail_url: thumbnailUrl,
      }
    }),
  analytics: (token, body) => apiFetch('/video.analytics', { token, body }),
  instagramAnalytics: (token, clientId, { since, until } = {}) =>
    apiFetch('/client.instagram-analytics', {
      token,
      body: { client_id: clientId, since, until },
    }),
  instagramAnalyticsInsights: (token, clientId, { since, until } = {}) =>
    apiFetch('/client.instagram-analytics.insights', {
      token,
      body: { client_id: clientId, since, until },
    }),
  connectionHealth: (token, clientId) =>
    apiFetch('/client.connection-health', { token, body: { client_id: clientId } }),
  listInstagramVideos: (token, clientId) =>
    apiFetch('/video.instagram.list', { token, body: { client_id: clientId } }),
  syncInstagramVideos: (token, clientId) =>
    apiFetch('/video.instagram.sync', { token, body: { client_id: clientId } }),

  listReports: (token, clientId, platform) =>
    apiFetch('/report.list', { token, body: { client_id: clientId, platform: platform || null } }),
  getReport: (token, reportId) =>
    apiFetch('/report.get', { token, body: { report_id: reportId } }),
  generateReport: (token, clientId, { reportMonth, channelIds, platform } = {}) =>
    apiFetch('/report.generate', {
      token,
      body: {
        client_id: clientId,
        report_month: reportMonth || null,
        channel_ids: channelIds || null,
        platform: platform || 'youtube',
      },
    }),
  refineReport: (token, reportId, prompt) =>
    apiFetch('/report.refine', {
      token,
      body: { report_id: reportId, prompt },
    }),
  fetchReportHtml: async (token, reportId) => {
    const response = await fetch(url(`/report.html/${reportId}`), {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!response.ok) throw new Error(await parseError(response))
    return response.text()
  },
  fetchReportPdfBlob: async (token, reportId) => {
    const response = await fetch(url(`/report.pdf/${reportId}`), {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!response.ok) throw new Error(await parseError(response))
    return response.blob()
  },

  adminUnlock: (adminPassword) =>
    apiFetch('/admin.unlock', { body: { admin_password: adminPassword } }),
  adminListUsers: (adminPassword) =>
    apiFetch('/admin.users.list', { body: { admin_password: adminPassword } }),
  adminCreateUser: (adminPassword, username, password) =>
    apiFetch('/admin.users.create', {
      body: { admin_password: adminPassword, username, password },
    }),
  adminDeleteUser: (adminPassword, username) =>
    apiFetch('/admin.users.delete', {
      body: { admin_password: adminPassword, username },
    }),
  adminResetPassword: (adminPassword, username, password) =>
    apiFetch('/admin.users.reset-password', {
      body: { admin_password: adminPassword, username, password },
    }),
  adminSetActive: (adminPassword, username, isActive) =>
    apiFetch('/admin.users.set-active', {
      body: { admin_password: adminPassword, username, is_active: isActive },
    }),

  // Social Scheduling and Queue API
  addSocialPostToQueue: (token, clientId, postId, targets = ['instagram'], scheduledAt = null) =>
    apiFetch('/social.post.queue.add', {
      token,
      body: {
        client_id: clientId,
        post_id: postId,
        targets,
        ...(scheduledAt ? { scheduled_at: scheduledAt } : {}),
      },
    }),
  updateSocialPostScheduleTime: (token, clientId, postId, scheduledAt) =>
    apiFetch('/social.post.schedule-time', {
      token,
      body: { client_id: clientId, post_id: postId, scheduled_at: scheduledAt },
    }),
  createManualSocialPostDraft: (token, clientId, fields) =>
    apiFetch('/social.post-draft.manual', {
      token,
      body: { client_id: clientId, ...fields },
    }),
  bulkQueueSocialPosts: (token, clientId, postIds, targets = ['instagram']) =>
    apiFetch('/social.post.queue.add_bulk', {
      token,
      body: { client_id: clientId, post_ids: postIds, targets },
    }),
  updateSocialPostTargets: (token, clientId, postId, targets = ['instagram']) =>
    apiFetch('/social.post.targets.update', {
      token,
      body: { client_id: clientId, post_id: postId, targets },
    }),
  removeSocialPostFromQueue: (token, clientId, postId) =>
    apiFetch('/social.post.queue.remove', {
      token,
      body: { client_id: clientId, post_id: postId },
    }),
  reorderSocialPostQueue: (token, clientId, orderedPostIds) =>
    apiFetch('/social.post.queue.reorder', {
      token,
      body: { client_id: clientId, ordered_post_ids: orderedPostIds },
    }),
  editSocialPostQueueCaption: (token, clientId, postId, caption) =>
    apiFetch('/social.post.queue.edit', {
      token,
      body: { client_id: clientId, post_id: postId, caption },
    }),
  getSocialSchedule: (token, clientId) =>
    apiFetch('/social.schedule.get', {
      token,
      body: { client_id: clientId, post_id: 'dummy' }, // using action request
    }),
  listSocialPostQueue: (token, clientId) =>
    apiFetch('/social.post.queue.list', {
      token,
      body: { client_id: clientId, post_id: 'dummy' },
    }),
  getFestivePosts: (token, clientId) =>
    apiFetch('/social.festivals.get', {
      token,
      body: { client_id: clientId },
    }),
  uploadFestivePost: (token, clientId, fields) =>
    apiFetch('/social.festivals.upload', {
      token,
      body: { client_id: clientId, ...fields },
    }),
  saveSocialSchedule: (
    token,
    clientId,
    frequency,
    selectedDays,
    autoFallback,
    postsPerDay,
    festiveAutoPublish,
    facebookAutoPublish = false,
    festiveFacebookAutoPublish = false,
  ) =>
    apiFetch('/social.schedule.save', {
      token,
      body: {
        client_id: clientId,
        frequency,
        selected_days: selectedDays,
        auto_fallback: autoFallback,
        posts_per_day: postsPerDay,
        festive_auto_publish: festiveAutoPublish,
        facebook_auto_publish: facebookAutoPublish,
        festive_facebook_auto_publish: festiveFacebookAutoPublish,
      },
    }),

  getWeeklyTracker: (token, clientId, year, month, week) =>
    apiFetch('/weekly.tracker.get', {
      token,
      body: { client_id: clientId, year, month, week },
    }),
  getWeeklyTrackerMonthSummary: (token, clientId, year, month) =>
    apiFetch('/weekly.tracker.month.summary', {
      token,
      body: { client_id: clientId, year, month },
    }),
  getWeeklyTrackerPocSummary: (token, year, month) =>
    apiFetch('/weekly.tracker.poc.summary', {
      token,
      body: { year, month },
    }),
  saveWeeklyTracker: (token, clientId, year, month, week, cards) =>
    apiFetch('/weekly.tracker.save', {
      token,
      body: { client_id: clientId, year, month, week, cards },
    }),
  markWeeklyTrackerMissed: (token, clientId) =>
    apiFetch('/weekly.tracker.mark-missed', {
      token,
      body: { client_id: clientId },
    }),
  getTrackerScriptLinks: (token, clientId) =>
    apiFetch('/weekly.tracker.script-links.get', {
      token,
      body: { client_id: clientId },
    }),
  attachTrackerScript: (token, clientId, { itemId, year, month, week, cardId } = {}) =>
    apiFetch('/weekly.tracker.attach-script', {
      token,
      body: {
        client_id: clientId,
        item_id: itemId,
        year,
        month,
        week,
        card_id: cardId || null,
      },
    }),
  addWeeklyTrackerNote: (token, fields) =>
    apiFetch('/weekly.tracker.note.add', {
      token,
      body: fields,
    }),
  submitClientVoice: (token, fields, file) => {
    const formData = new FormData()
    formData.append('client_id', fields.clientId)
    formData.append('year', String(fields.year))
    formData.append('month', String(fields.month))
    formData.append('week', String(fields.week))
    formData.append('card_id', fields.cardId)
    formData.append('file', file)
    return apiFetch('/weekly.tracker.client.voice', { token, formData })
  },
  requestVoiceAgain: (token, fields) =>
    apiFetch('/weekly.tracker.voice.rerequest', {
      token,
      body: {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
        message: fields.message || '',
      },
    }),
  downloadVoiceRecording: async (token, fields) => {
    let response
    try {
      response = await fetch(url('/weekly.tracker.voice.download'), {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          client_id: fields.clientId,
          year: fields.year,
          month: fields.month,
          week: fields.week,
          card_id: fields.cardId,
        }),
      })
    } catch (err) {
      throw new Error(networkErrorMessage(err, '/weekly.tracker.voice.download'))
    }
    if (!response.ok) throw new Error(await parseError(response))
    const blob = await response.blob()
    const match = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')
    return { blob, filename: match?.[1] || 'voice.webm' }
  },
  addClientReview: (token, fields) =>
    apiFetch('/weekly.tracker.client.review', {
      token,
      body: {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
        text: fields.text,
        timestamp_seconds: fields.timestampSeconds || 0,
      },
    }),
  shareTrackerVideo: (token, fields) =>
    apiFetch('/weekly.tracker.video.share', {
      token,
      body: {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
      },
    }),
  ingestTrackerDriveVideo: (token, fields) =>
    apiFetch('/weekly.tracker.video.ingest_drive', {
      token,
      body: {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
        drive_url: fields.driveUrl,
      },
    }),
  cancelTrackerDriveTransfer: (token, fields) =>
    apiFetch('/weekly.tracker.video.transfer.cancel', {
      token,
      body: {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
      },
    }),
  getPublicSharedVideo: (shareToken) =>
    fetch(url(`/share/video/${encodeURIComponent(shareToken)}`)).then(async (response) => {
      if (!response.ok) throw new Error(await parseError(response))
      const text = await response.text()
      try {
        return JSON.parse(text)
      } catch {
        throw new Error(
          'Share API returned HTML instead of JSON. Restart the Vite dev server so /share proxies to the API.',
        )
      }
    }),
  /** Same-origin via Vite proxy locally; absolute API URL in production. Forces attachment download. */
  publicSharedVideoDownloadUrl: (shareToken) =>
    url(`/share/video/${encodeURIComponent(shareToken)}/download`),
  addPublicSharedVideoComment: (shareToken, fields) =>
    apiFetch(`/share/video/${encodeURIComponent(shareToken)}/comment`, {
      body: {
        text: fields.text,
        timestamp_seconds: fields.timestampSeconds || 0,
        author_name: fields.authorName || '',
      },
    }),
  clientVideoDecision: (token, fields) =>
    apiFetch('/weekly.tracker.client.decision', {
      token,
      body: {
        client_id: fields.clientId,
        year: fields.year,
        month: fields.month,
        week: fields.week,
        card_id: fields.cardId,
        action: fields.action,
        topic_id: fields.topicId || '',
      },
    }),
  uploadWeeklyTrackerFile: (token, fields, file, onProgress) =>
    uploadTrackerFile(token, fields, file, onProgress),
  getCustomTracker: (token, clientId) =>
    apiFetch('/custom.tracker.get', {
      token,
      body: { client_id: clientId },
    }),
  saveCustomTracker: (token, clientId, tasks) =>
    apiFetch('/custom.tracker.save', {
      token,
      body: { client_id: clientId, tasks },
    }),
  getEditTrackerMeta: (token) =>
    apiFetch('/edit.tracker.meta', { token, body: {} }),
  getEditTrackerBoard: (token, { week_offset = 0, working_weekdays } = {}) =>
    apiFetch('/edit.tracker.board', {
      token,
      body: { week_offset, working_weekdays },
    }),
  assignEditTracker: (token, { week_offset = 0, working_weekdays } = {}) =>
    apiFetch('/edit.tracker.assign', {
      token,
      body: { week_offset, working_weekdays },
    }),
  patchEditTrackerCard: (token, fields) =>
    apiFetch('/edit.tracker.card.patch', {
      token,
      body: fields,
    }),
  getEditTrackerSettings: (token) =>
    apiFetch('/edit.tracker.settings', { token, body: {} }),
  patchEditTrackerSettings: (token, fields) =>
    apiFetch('/edit.tracker.settings.patch', {
      token,
      body: fields,
    }),
  getTrackerSheetAll: (token, year, month) =>
    apiFetch('/tracker.sheet.all', {
      token,
      body: { year, month },
    }),
  saveTrackerSheetComment: (token, { clientId, year, month, week, rowKey, comment }) =>
    apiFetch('/tracker.sheet.comment.save', {
      token,
      body: {
        client_id: clientId,
        year,
        month,
        week,
        row_key: rowKey,
        comment,
      },
    }),
  getDoctorReference: (token, clientId) =>
    apiFetch('/client.doctor-reference.get', {
      token,
      body: { client_id: clientId },
    }),
  saveDoctorReference: (token, clientId, sections) =>
    apiFetch('/client.doctor-reference.save', {
      token,
      body: { client_id: clientId, sections },
    }),
  getClientCredentials: (token, clientId) =>
    apiFetch('/client.credentials.get', {
      token,
      body: { client_id: clientId },
    }),
  saveClientCredentials: (token, clientId, credentials) =>
    apiFetch('/client.credentials.save', {
      token,
      body: { client_id: clientId, credentials },
    }),

  listProjectMembers: (token, projectId) =>
    apiFetch('/project.members.list', {
      token,
      body: { project_id: projectId },
    }),
  setProjectMember: (token, projectId, { user_id, email, domains }) =>
    apiFetch('/project.members.set', {
      token,
      body: {
        project_id: projectId,
        ...(user_id ? { user_id } : {}),
        ...(email ? { email } : {}),
        domains,
      },
    }),
  removeProjectMember: (token, projectId, { user_id, email } = {}) =>
    apiFetch('/project.members.remove', {
      token,
      body: {
        project_id: projectId,
        ...(user_id ? { user_id } : {}),
        ...(email ? { email } : {}),
      },
    }),

  listWebsiteSchemaPresets: (token) =>
    apiFetch('/website.schema.presets', { token, body: {} }),
  listWebsiteCollections: (token, clientId) =>
    apiFetch('/website.collection.list', {
      token,
      body: { client_id: clientId },
    }),
  getWebsiteCollection: (token, clientId, collectionId) =>
    apiFetch('/website.collection.get', {
      token,
      body: { client_id: clientId, collection_id: collectionId },
    }),
  createWebsiteCollection: (token, clientId, { name, slug, preset, schema, entry_schema, ai_context } = {}) =>
    apiFetch('/website.collection.create', {
      token,
      body: {
        client_id: clientId,
        name,
        slug: slug || undefined,
        preset: preset || undefined,
        schema: schema || entry_schema || undefined,
        ai_context: ai_context || {},
      },
    }),
  updateWebsiteCollection: (token, clientId, collectionId, patch) =>
    apiFetch('/website.collection.update', {
      token,
      body: { client_id: clientId, collection_id: collectionId, ...patch },
    }),
  deleteWebsiteCollection: (token, clientId, collectionId) =>
    apiFetch('/website.collection.delete', {
      token,
      body: { client_id: clientId, collection_id: collectionId },
    }),
  listWebsiteEntries: (token, clientId, collectionId, status) =>
    apiFetch('/website.entry.list', {
      token,
      body: {
        client_id: clientId,
        collection_id: collectionId,
        ...(status ? { status } : {}),
      },
    }),
  getWebsiteEntry: (token, clientId, entryId) =>
    apiFetch('/website.entry.get', {
      token,
      body: { client_id: clientId, entry_id: entryId },
    }),
  createWebsiteEntry: (token, clientId, collectionId, { entry, data, status } = {}) =>
    apiFetch('/website.entry.create', {
      token,
      body: {
        client_id: clientId,
        collection_id: collectionId,
        entry: entry || data || {},
        status: status || 'draft',
      },
    }),
  updateWebsiteEntry: (token, clientId, entryId, patch) =>
    apiFetch('/website.entry.update', {
      token,
      body: { client_id: clientId, entry_id: entryId, ...patch },
    }),
  deleteWebsiteEntry: (token, clientId, entryId) =>
    apiFetch('/website.entry.delete', {
      token,
      body: { client_id: clientId, entry_id: entryId },
    }),
  generateWebsiteEntry: (token, clientId, collectionId, prompt = '') =>
    apiFetch('/website.entry.generate', {
      token,
      body: { client_id: clientId, collection_id: collectionId, prompt },
    }),
  listWebsiteMedia: (token, clientId) =>
    apiFetch('/website.media.list', {
      token,
      body: { client_id: clientId },
    }),
  getWebsiteMedia: (token, clientId, mediaId) =>
    apiFetch('/website.media.get', {
      token,
      body: { client_id: clientId, media_id: mediaId },
    }),
  getWebsiteMediaUploadUrl: (token, clientId, { filename, content_type, size_bytes } = {}) =>
    apiFetch('/website.media.upload_url', {
      token,
      body: {
        client_id: clientId,
        filename: filename || 'upload',
        content_type: content_type || 'application/octet-stream',
        size_bytes: size_bytes || undefined,
      },
    }),
  createWebsiteMedia: (token, clientId, { url, filename, alt_text, content_type, size_bytes, metadata } = {}) =>
    apiFetch('/website.media.create', {
      token,
      body: {
        client_id: clientId,
        url,
        filename: filename || '',
        alt_text: alt_text || '',
        content_type: content_type || undefined,
        size_bytes: size_bytes || undefined,
        metadata: metadata || {},
      },
    }),
  async uploadWebsiteMediaFile(token, clientId, file, { alt_text } = {}) {
    const upload = await this.getWebsiteMediaUploadUrl(token, clientId, {
      filename: file.name,
      content_type: file.type || 'application/octet-stream',
      size_bytes: file.size,
    })
    const putRes = await fetch(upload.upload_url, {
      method: 'PUT',
      headers: { 'Content-Type': file.type || 'application/octet-stream' },
      body: file,
    })
    if (!putRes.ok) {
      const errText = await putRes.text().catch(() => '')
      throw new Error(errText || 'Upload to storage failed')
    }
    return this.createWebsiteMedia(token, clientId, {
      url: upload.public_url,
      filename: file.name,
      alt_text: alt_text || file.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' '),
      content_type: file.type || 'application/octet-stream',
      size_bytes: file.size,
      metadata: { object_key: upload.object_key },
    })
  },
  updateWebsiteMedia: (token, clientId, mediaId, patch) =>
    apiFetch('/website.media.update', {
      token,
      body: { client_id: clientId, media_id: mediaId, ...patch },
    }),
  deleteWebsiteMedia: (token, clientId, mediaId) =>
    apiFetch('/website.media.delete', {
      token,
      body: { client_id: clientId, media_id: mediaId },
    }),
  listWebsiteApiTokens: (token, clientId) =>
    apiFetch('/website.api_token.list', {
      token,
      body: { client_id: clientId },
    }),
  createWebsiteApiToken: (token, clientId, name = 'Production website') =>
    apiFetch('/website.api_token.create', {
      token,
      body: { client_id: clientId, name },
    }),
  revokeWebsiteApiToken: (token, clientId, apiKeyId) =>
    apiFetch('/website.api_token.revoke', {
      token,
      body: { client_id: clientId, api_key_id: apiKeyId },
    }),

  getWebsiteReportsSettings: (token, clientId) =>
    apiFetch('/website.reports.settings.get', {
      token,
      body: { client_id: clientId },
    }),
  updateWebsiteReportsSettings: (token, clientId, trackerConfig) =>
    apiFetch('/website.reports.settings.update', {
      token,
      body: { client_id: clientId, tracker_config: trackerConfig },
    }),
  startWebsiteGoogleConnect: (token, clientId) =>
    apiFetch('/website.reports.google.connect.start', {
      token,
      body: { client_id: clientId },
    }),
  disconnectWebsiteGoogle: (token, clientId) =>
    apiFetch('/website.reports.google.disconnect', {
      token,
      body: { client_id: clientId },
    }),
  listWebsiteReportsProperties: (token, clientId) =>
    apiFetch('/website.reports.properties.list', {
      token,
      body: { client_id: clientId },
    }),
  getWebsiteGscPerformance: (token, clientId, { months = 3, rowLimit = 25 } = {}) =>
    apiFetch('/website.reports.gsc.performance', {
      token,
      body: { client_id: clientId, months, row_limit: rowLimit },
    }),

  listWebsiteMonthlyReports: (token, clientId) =>
    apiFetch('/website.reports.monthly.list', {
      token,
      body: { client_id: clientId },
    }),
  getWebsiteMonthlyReport: (token, clientId, reportId) =>
    apiFetch('/website.reports.monthly.get', {
      token,
      body: { client_id: clientId, report_id: reportId },
    }),
  generateWebsiteMonthlyReport: (token, clientId, reportMonth) =>
    apiFetch('/website.reports.monthly.generate', {
      token,
      body: { client_id: clientId, report_month: reportMonth },
    }),
  refineWebsiteMonthlyReport: (token, clientId, reportId, prompt) =>
    apiFetch('/website.reports.monthly.refine', {
      token,
      body: { client_id: clientId, report_id: reportId, prompt },
    }),
  finalizeWebsiteMonthlyReport: (token, clientId, reportId) =>
    apiFetch('/website.reports.monthly.finalize', {
      token,
      body: { client_id: clientId, report_id: reportId },
    }),
  reviseWebsiteMonthlyReport: (token, clientId, reportId) =>
    apiFetch('/website.reports.monthly.revise', {
      token,
      body: { client_id: clientId, report_id: reportId },
    }),
  fetchWebsiteMonthlyReportHtml: async (token, reportId) => {
    const response = await fetch(url(`/website.reports.monthly.html/${reportId}`), {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!response.ok) throw new Error(await parseError(response))
    return response.text()
  },
  fetchWebsiteMonthlyReportPdfBlob: async (token, reportId) => {
    const response = await fetch(url(`/website.reports.monthly.pdf/${reportId}`), {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!response.ok) throw new Error(await parseError(response))
    return response.blob()
  },
  gbpLogin: (token, clientId) =>
    apiFetch('/gbp.login', { token, body: { client_id: clientId } }),
  gbpConnectionGet: (token, clientId) =>
    apiFetch('/gbp.connection.get', { token, body: { client_id: clientId } }),
  gbpDisconnect: (token, clientId) =>
    apiFetch('/gbp.disconnect', { token, body: { client_id: clientId } }),
  gbpLocationsAvailable: (token, clientId) =>
    apiFetch('/gbp.locations.available', { token, body: { client_id: clientId } }),
  gbpSelectLocations: (token, clientId, locationIds) =>
    apiFetch('/gbp.locations.select', {
      token,
      body: { client_id: clientId, location_ids: locationIds },
    }),
  gbpSetActiveLocation: (token, clientId, locationId) =>
    apiFetch('/gbp.locations.set-active', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpProfileGet: (token, clientId, locationId) =>
    apiFetch('/gbp.profile.get', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpProfilePatch: (token, clientId, locationId, updateMask, location, appointment) =>
    apiFetch('/gbp.profile.patch', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        update_mask: updateMask,
        location,
        update_appointment: !!appointment?.update,
        appointment_uri: appointment?.uri || '',
      },
    }),
  gbpCategorySearch: (token, clientId, query) =>
    apiFetch('/gbp.categories.search', { token, body: { client_id: clientId, query } }),
  gbpReviewsList: (token, clientId, locationId, filters = {}) =>
    apiFetch('/gbp.reviews.list', {
      token,
      body: { client_id: clientId, location_id: locationId, ...filters },
    }),
  gbpReviewsAll: (token, clientId, locationId, filters = {}) =>
    apiFetch('/gbp.reviews.all', {
      token,
      body: { client_id: clientId, location_id: locationId, ...filters },
    }),
  gbpReviewReply: (token, clientId, reviewName, comment) =>
    apiFetch('/gbp.reviews.reply', {
      token,
      body: { client_id: clientId, review_name: reviewName, comment },
    }),
  gbpReviewReplyDelete: (token, clientId, reviewName) =>
    apiFetch('/gbp.reviews.reply.delete', {
      token,
      body: { client_id: clientId, review_name: reviewName },
    }),
  gbpReviewDrafts: (token, clientId) =>
    apiFetch('/gbp.reviews.drafts.list', { token, body: { client_id: clientId } }),
  gbpReviewThemes: (token, clientId, reviews) =>
    apiFetch('/gbp.reviews.themes', {
      token,
      body: {
        client_id: clientId,
        reviews: reviews.map((review) => ({
          star_rating: review.starRating,
          comment: review.comment || '',
        })),
      },
    }),
  gbpPublishDraft: (token, clientId, draftId, comment) =>
    apiFetch('/gbp.reviews.drafts.publish', {
      token,
      body: { client_id: clientId, draft_id: draftId, comment },
    }),
  gbpSaveSettings: (token, clientId, settings) =>
    apiFetch('/gbp.settings.save', { token, body: { client_id: clientId, ...settings } }),
  gbpPostsList: (token, clientId, locationId) =>
    apiFetch('/gbp.posts.list', { token, body: { client_id: clientId, location_id: locationId } }),
  gbpPostCreate: (token, clientId, payload) =>
    apiFetch('/gbp.posts.create', { token, body: { client_id: clientId, ...payload } }),
  gbpPostImage: (token, clientId, file) => {
    const formData = new FormData()
    formData.append('client_id', clientId)
    formData.append('file', file)
    return apiFetch('/gbp.posts.image', { token, formData })
  },
  gbpPostPatch: (token, clientId, postName, summary) =>
    apiFetch('/gbp.posts.patch', {
      token,
      body: { client_id: clientId, location_id: 'unused', post_name: postName, summary },
    }),
  gbpPostDelete: (token, clientId, name) =>
    apiFetch('/gbp.posts.delete', { token, body: { client_id: clientId, name } }),
  gbpMediaList: (token, clientId, locationId) =>
    apiFetch('/gbp.media.list', { token, body: { client_id: clientId, location_id: locationId } }),
  gbpMediaUpload: (token, clientId, locationId, category, file) => {
    const formData = new FormData()
    formData.append('client_id', clientId)
    formData.append('location_id', locationId)
    formData.append('category', category)
    formData.append('file', file)
    return apiFetch('/gbp.media.upload', { token, formData })
  },
  gbpMediaDelete: (token, clientId, name) =>
    apiFetch('/gbp.media.delete', { token, body: { client_id: clientId, name } }),
  gbpPerformance: (token, clientId, startDate, endDate, locationId) =>
    apiFetch('/gbp.performance.get', {
      token,
      body: {
        client_id: clientId,
        start_date: startDate,
        end_date: endDate,
        ...(locationId ? { location_id: locationId } : {}),
      },
    }),
  gbpKeywords: (token, clientId, startDate, endDate, locationId) =>
    apiFetch('/gbp.performance.keywords', {
      token,
      body: {
        client_id: clientId,
        start_date: startDate,
        end_date: endDate,
        ...(locationId ? { location_id: locationId } : {}),
      },
    }),
  gbpOverview: (token, clientId, locationId) =>
    apiFetch('/gbp.overview.get', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpOptimize: (token, clientId, locationId) =>
    apiFetch('/gbp.optimize.audit', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpOptimizeGet: (token, clientId, locationId) =>
    apiFetch('/gbp.optimize.get', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpOptimizeRefresh: (token, clientId, locationId, options = {}) =>
    apiFetch('/gbp.optimize.refresh', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        force: Boolean(options.force),
        include_search_keywords: options.include_search_keywords !== false,
      },
    }),
  gbpOptimizeRun: (token, clientId, locationId, instruction = '', latitude = null, longitude = null) =>
    apiFetch('/gbp.optimize.run', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        instruction,
        latitude,
        longitude,
      },
    }),
  gbpOptimizePdfBlob: async (token, clientId, locationId) => {
    const response = await fetch(url('/gbp.optimize.pdf'), {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ client_id: clientId, location_id: locationId }),
    })
    if (!response.ok) throw new Error(await parseError(response))
    return response.blob()
  },
  gbpOptimizeApplyScore: (token, clientId, locationId, description = '', addedServices = []) =>
    apiFetch('/gbp.optimize.apply-score', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        description,
        added_services: addedServices,
      },
    }),
  gbpLogApply: (token, clientId, locationId, entry) =>
    apiFetch('/gbp.optimize.apply-log', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        kind: entry.kind,
        before: entry.before || '',
        after: entry.after || '',
        summary: entry.summary || '',
      },
    }),
  gbpResults: (token, clientId, locationId, ranges) =>
    apiFetch('/gbp.results.get', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        range_a_start: ranges?.a?.start || '',
        range_a_end: ranges?.a?.end || '',
        range_b_start: ranges?.b?.start || '',
        range_b_end: ranges?.b?.end || '',
      },
    }),
  gbpReviewInsights: (token, clientId, locationId) =>
    apiFetch('/gbp.reviews.insights', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpPostSchedule: (token, clientId, locationId) =>
    apiFetch('/gbp.posts.schedule.get', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpSavePostSchedule: (token, clientId, locationId, schedule) =>
    apiFetch('/gbp.posts.schedule.save', {
      token,
      body: { client_id: clientId, location_id: locationId, ...schedule },
    }),
  gbpPostDrafts: (token, clientId, locationId) =>
    apiFetch('/gbp.posts.drafts.list', {
      token,
      body: { client_id: clientId, location_id: locationId },
    }),
  gbpQueuePostDraft: (token, clientId, draftId, summary) =>
    apiFetch('/gbp.posts.queue.add', {
      token,
      body: { client_id: clientId, location_id: '', draft_id: draftId, summary },
    }),
  gbpUnqueuePostDraft: (token, clientId, draftId) =>
    apiFetch('/gbp.posts.queue.remove', {
      token,
      body: { client_id: clientId, location_id: '', draft_id: draftId },
    }),
  gbpReorderPostQueue: (token, clientId, locationId, draftIds) =>
    apiFetch('/gbp.posts.queue.reorder', {
      token,
      body: { client_id: clientId, location_id: locationId, draft_ids: draftIds },
    }),
  gbpGeneratePostDrafts: (token, clientId, locationId, postsPerDay, referenceUrls = [], post = {}) =>
    apiFetch('/gbp.posts.drafts.generate', {
      token,
      body: {
        client_id: clientId,
        location_id: locationId,
        ...(postsPerDay ? { posts_per_day: postsPerDay } : {}),
        reference_urls: referenceUrls,
        topic_type: post.topic_type || 'STANDARD',
        event_title: post.event_title || '',
        event_start: post.event_start || '',
        event_end: post.event_end || '',
        coupon_code: post.coupon_code || '',
      },
    }),
  gbpSavePostDraft: (token, clientId, draftId, summary) =>
    apiFetch('/gbp.posts.drafts.save', {
      token,
      body: { client_id: clientId, location_id: '', draft_id: draftId, summary },
    }),
  gbpPublishPostDraft: (token, clientId, draftId, summary) =>
    apiFetch('/gbp.posts.drafts.publish', {
      token,
      body: { client_id: clientId, location_id: '', draft_id: draftId, summary },
    }),
  gbpDiscardPostDraft: (token, clientId, draftId) =>
    apiFetch('/gbp.posts.drafts.discard', {
      token,
      body: { client_id: clientId, location_id: '', draft_id: draftId },
    }),
  gbpRetryPostImage: (token, clientId, draftId) =>
    apiFetch('/gbp.posts.drafts.retry-image', {
      token,
      body: { client_id: clientId, location_id: '', draft_id: draftId },
    }),
}

export default api
