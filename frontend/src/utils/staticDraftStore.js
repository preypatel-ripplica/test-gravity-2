/** Durable static-post draft store: IndexedDB primary, localStorage mirror. */

const IDB_NAME = 'pv-static-drafts'
const IDB_STORE = 'libraries'
const LS_PREFIX = 'pv-static:v1:'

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
  return (Number(p.step) || 0) * 100
    + (p.idea ? 10 : 0)
    + (Array.isArray(p.imgs) ? Math.min(p.imgs.length, 5) : 0)
    + (p.socialPostId ? 20 : 0)
    + (p.createMode === 'ai' || p.createMode === 'designer' ? 5 : 0)
    + (p.done ? 30 : 0)
}

function readLocal(clientId) {
  try {
    const raw = localStorage.getItem(`${LS_PREFIX}${clientId}`)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (parsed?.pieces?.length) return parsed
  } catch (err) {
    console.warn('[static-draft] local read failed', err)
  }
  return null
}

function writeLocal(clientId, library) {
  try {
    localStorage.setItem(`${LS_PREFIX}${clientId}`, JSON.stringify(library))
    return true
  } catch (err) {
    console.warn('[static-draft] local write failed', err)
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
    console.warn('[static-draft] idb read failed', err)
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
    console.warn('[static-draft] idb write failed', err)
    return false
  }
}

function preferPiece(a, b) {
  if (!a) return b
  if (!b) return a
  return progressScore(a) >= progressScore(b) ? a : b
}

function mergeLibraries(live, disk) {
  if (!disk?.pieces?.length) return live
  if (!live?.pieces?.length) return disk
  const byId = new Map()
  for (const p of disk.pieces) byId.set(p.id, p)
  for (const p of live.pieces) byId.set(p.id, preferPiece(p, byId.get(p.id)))
  const pieces = [...byId.values()]
  const best = [...pieces].sort((a, b) => progressScore(b) - progressScore(a))[0]
  const activeId = live.activeId && pieces.some((p) => p.id === live.activeId)
    ? live.activeId
    : (best?.id || pieces[0]?.id || '')
  return { activeId, pieces, savedAt: Date.now() }
}

export async function loadStaticLibrary(clientId) {
  if (!clientId) return null
  const [idb, ls] = await Promise.all([readIdb(clientId), Promise.resolve(readLocal(clientId))])
  const pick = (() => {
    if (!idb?.pieces?.length) return ls
    if (!ls?.pieces?.length) return idb
    const score = (lib) => Math.max(...lib.pieces.map(progressScore)) * 10 + lib.pieces.length
    return score(idb) >= score(ls) ? idb : ls
  })()
  if (!pick?.pieces?.length) return null
  const preferred = [...pick.pieces].sort((a, b) => progressScore(b) - progressScore(a))[0]
  const activeId = pick.activeId && pick.pieces.some((p) => p.id === pick.activeId)
    ? pick.activeId
    : preferred.id
  return { activeId, pieces: pick.pieces, savedAt: pick.savedAt || Date.now() }
}

export async function saveStaticLibrary(clientId, library) {
  if (!clientId || !library?.pieces?.length) return false
  const disk = await loadStaticLibrary(clientId)
  const merged = mergeLibraries({ ...library, savedAt: Date.now() }, disk)
  const idbOk = await writeIdb(clientId, merged)
  const lsOk = writeLocal(clientId, merged)
  return idbOk || lsOk
}

export { progressScore }
