/** Durable video-draft store: IndexedDB primary, localStorage mirror. */

const IDB_NAME = 'pv-video-drafts'
const IDB_STORE = 'libraries'
const LS_PREFIX = 'pv-library:v2:'
const LS_PREFIX_V1 = 'pv-library:v1:'

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IDB_NAME, 1)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(IDB_STORE)) db.createObjectStore(IDB_STORE)
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error || new Error('IndexedDB open failed'))
  })
}

function progressScore(p) {
  if (!p) return 0
  return (Number(p.step) || 0) * 1000
    + (Number(p.max) || 0) * 100
    + (Array.isArray(p.sections) ? p.sections.length : 0) * 10
    + (Array.isArray(p.script) ? p.script.filter(Boolean).length : 0)
    + (p.committed ? 5 : 0)
    + (p.suggestion ? 3 : 0)
    + (Array.isArray(p.board) ? Math.min(p.board.length, 9) : 0)
}

function libraryScore(lib) {
  if (!lib?.pieces?.length) return 0
  const best = Math.max(...lib.pieces.map(progressScore))
  return best * 10 + lib.pieces.length + (Number(lib.savedAt) || 0) / 1e15
}

function preferLibrary(a, b) {
  if (!a?.pieces?.length) return b || null
  if (!b?.pieces?.length) return a
  return libraryScore(a) >= libraryScore(b) ? a : b
}

function preferPiece(a, b) {
  if (!a) return b
  if (!b) return a
  return progressScore(a) >= progressScore(b) ? a : b
}

function readLocal(clientId) {
  for (const key of [`${LS_PREFIX}${clientId}`, `${LS_PREFIX_V1}${clientId}`]) {
    try {
      const raw = localStorage.getItem(key)
      if (!raw) continue
      const parsed = JSON.parse(raw)
      if (parsed?.pieces?.length) return parsed
    } catch (err) {
      console.warn('[draft-store] local read failed', key, err)
    }
  }
  return null
}

function writeLocal(clientId, library) {
  try {
    localStorage.setItem(`${LS_PREFIX}${clientId}`, JSON.stringify(library))
    return true
  } catch (err) {
    console.warn('[draft-store] local write failed', err)
    return false
  }
}

async function readIdb(clientId) {
  try {
    const db = await openDb()
    const row = await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, 'readonly')
      const req = tx.objectStore(IDB_STORE).get(clientId)
      req.onsuccess = () => resolve(req.result || null)
      req.onerror = () => reject(req.error)
    })
    db.close()
    if (row?.pieces?.length) return row
  } catch (err) {
    console.warn('[draft-store] idb read failed', err)
  }
  return null
}

async function writeIdb(clientId, library) {
  try {
    const db = await openDb()
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, 'readwrite')
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
      tx.objectStore(IDB_STORE).put(library, clientId)
    })
    db.close()
    return true
  } catch (err) {
    console.warn('[draft-store] idb write failed', err)
    return false
  }
}

function mergeLibraries(live, disk) {
  if (!disk?.pieces?.length) return live
  if (!live?.pieces?.length) return disk
  const byId = new Map()
  for (const p of disk.pieces) byId.set(p.id, p)
  for (const p of live.pieces) {
    byId.set(p.id, preferPiece(p, byId.get(p.id)))
  }
  const pieces = [...byId.values()]
  const activeFromLive = live.activeId && pieces.some((p) => p.id === live.activeId)
    ? live.activeId
    : null
  const best = [...pieces].sort((a, b) => progressScore(b) - progressScore(a))[0]
  return {
    activeId: activeFromLive && progressScore(pieces.find((p) => p.id === activeFromLive) || {}) > 0
      ? activeFromLive
      : (best?.id || pieces[0]?.id || ''),
    pieces,
    savedAt: Math.max(Number(live.savedAt) || 0, Number(disk.savedAt) || 0, Date.now()),
  }
}

/** Load best available library for client. Never invents a draft. */
export async function loadDraftLibrary(clientId) {
  if (!clientId) return null
  const [idb, ls] = await Promise.all([readIdb(clientId), Promise.resolve(readLocal(clientId))])
  const best = preferLibrary(idb, ls)
  if (!best?.pieces?.length) return null
  // Drop empty shells when a real draft exists
  let pieces = best.pieces
  if (pieces.some((p) => progressScore(p) > 0) && pieces.length > 1) {
    pieces = pieces.filter((p) => progressScore(p) > 0)
  }
  const preferred = [...pieces].sort((a, b) => progressScore(b) - progressScore(a))[0]
  const activeId = best.activeId && pieces.some((p) => p.id === best.activeId && progressScore(p) > 0)
    ? best.activeId
    : preferred.id
  return { activeId, pieces, savedAt: best.savedAt || Date.now() }
}

/** Save library. Merges with disk so a stale empty in-memory state cannot wipe progress. */
export async function saveDraftLibrary(clientId, library) {
  if (!clientId || !library?.pieces?.length) return false
  const disk = preferLibrary(await readIdb(clientId), readLocal(clientId))
  const merged = mergeLibraries(
    { ...library, savedAt: Date.now() },
    disk,
  )
  const idbOk = await writeIdb(clientId, merged)
  const lsOk = writeLocal(clientId, merged)
  return idbOk || lsOk
}

export { progressScore }
