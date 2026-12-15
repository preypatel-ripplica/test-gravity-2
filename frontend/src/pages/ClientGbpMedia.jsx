import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useOutletContext } from 'react-router-dom'
import api from '../api'
import { GbpConnectPrompt, GbpHeader, GbpPickLocation } from '../components/gbp/GbpChrome'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'

const CATEGORIES = [
  ['ADDITIONAL', 'Additional'],
  ['COVER', 'Cover'],
  ['PROFILE', 'Profile'],
  ['EXTERIOR', 'Exterior'],
  ['INTERIOR', 'Interior'],
  ['AT_WORK', 'At work'],
  ['PRODUCT', 'Product'],
  ['TEAMS', 'Team'],
  ['FOOD_AND_DRINK', 'Food and drink'],
  ['MENU', 'Menu'],
  ['COMMON_AREA', 'Common area'],
  ['ROOMS', 'Rooms'],
]

const CATEGORY_LABEL = Object.fromEntries(CATEGORIES)

export default function ClientGbpMedia() {
  const { client, clientId, connected, activeLocation, loadingBundle } = useOutletContext()
  const { token } = useAuth()
  const { toast } = useUI()
  const [media, setMedia] = useState([])
  const [category, setCategory] = useState('ADDITIONAL')
  const [file, setFile] = useState(null)
  const [loading, setLoading] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  const [zoom, setZoom] = useState(null)
  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const fileRef = useRef(null)

  async function load() {
    if (!activeLocation) return
    setLoading(true)
    try {
      const data = await api.gbpMediaList(token, clientId, activeLocation.location_id)
      setMedia(data.media || [])
      setError('')
    } catch (err) {
      const message = err.message || 'Could not load media.'
      setError(message)
      toast(message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (connected && activeLocation) void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connected, activeLocation?.location_id])

  async function upload(event) {
    event.preventDefault()
    if (!file || uploading) return
    setUploading(true)
    setError('')
    try {
      await api.gbpMediaUpload(token, clientId, activeLocation.location_id, category, file)
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      toast('Media uploaded.', 'success')
      await load()
    } catch (err) {
      const message = err.message || 'The photo could not be uploaded.'
      setError(message)
      toast(message, 'error')
    } finally {
      setUploading(false)
    }
  }

  async function confirmRemove() {
    if (!pendingDelete || deleting) return
    setDeleting(true)
    try {
      await api.gbpMediaDelete(token, clientId, pendingDelete.name)
      setPendingDelete(null)
      toast('Media deleted.', 'success')
      await load()
    } catch (err) {
      const message = err.message || 'The photo could not be deleted.'
      setError(message)
      toast(message, 'error')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <>
      <GbpHeader
        client={client}
        clientId={clientId}
        title="Media"
        subtitle="Photos and videos on the active Google Business location."
        connected={connected}
      />
      {!connected ? (
        <GbpConnectPrompt clientId={clientId} />
      ) : !activeLocation && !loadingBundle ? (
        <GbpPickLocation clientId={clientId} />
      ) : (
        <div className="gbp-stack">
          <form className="card profile-form social-card" onSubmit={upload}>
            <h2>Upload</h2>
            <label className="gbp-field">
              <span>Category</span>
              <select value={category} onChange={(event) => setCategory(event.target.value)}>
                {CATEGORIES.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <div className="gbp-file-pick">
              <input
                ref={fileRef}
                id="gbp-media-file"
                type="file"
                accept="image/*,video/*"
                hidden
                onChange={(event) => { setFile(event.target.files?.[0] || null); setError('') }}
              />
              <label htmlFor="gbp-media-file" className="gbp-file-pin" title="Upload from this computer">
                <i className="fa-solid fa-paperclip" />
              </label>
              <span className="gbp-file-name">{file ? file.name : 'No file chosen'}</span>
            </div>
            {error ? <p className="gbp-error" role="alert">{error}</p> : null}
            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={!file || uploading}>
                {uploading ? 'Uploading…' : 'Upload'}
              </button>
            </div>
          </form>
          {loading ? <p>Loading media…</p> : (
            <div className="gbp-media-grid">
              {media.map((item) => {
                const full = item.googleUrl || item.thumbnailUrl
                const categoryName = item.locationAssociation?.category
                return (
                  <article key={item.name} className="card gbp-media-card">
                    <button
                      type="button"
                      className="gbp-media-open"
                      onClick={() => full && setZoom({ src: full, label: CATEGORY_LABEL[categoryName] || categoryName || 'Photo' })}
                    >
                      {full ? <img src={item.thumbnailUrl || full} alt="" /> : <div className="text-muted">No preview</div>}
                    </button>
                    <div className="gbp-media-meta">
                      <p>{CATEGORY_LABEL[categoryName] || categoryName || item.mediaFormat}</p>
                      <button type="button" className="gbp-icon-btn" aria-label="Delete photo" onClick={() => setPendingDelete(item)}>
                        <i className="fa-solid fa-trash" />
                      </button>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
          {pendingDelete && createPortal(
            <div
              className="modal-overlay gbp-confirm-overlay"
              role="dialog"
              aria-modal="true"
              aria-labelledby="gbp-delete-title"
              onClick={() => !deleting && setPendingDelete(null)}
            >
              <div className="modal-card gbp-confirm-card" onClick={(event) => event.stopPropagation()}>
                <div className="modal-header">
                  <h3 id="gbp-delete-title">Delete this photo?</h3>
                  <button type="button" className="modal-close-btn" aria-label="Close" disabled={deleting} onClick={() => setPendingDelete(null)}>
                    <i className="fa-solid fa-xmark" />
                  </button>
                </div>
                <div className="modal-body gbp-confirm-body">
                  {(pendingDelete.thumbnailUrl || pendingDelete.googleUrl) ? (
                    <img
                      className="gbp-confirm-thumb"
                      src={pendingDelete.thumbnailUrl || pendingDelete.googleUrl}
                      alt=""
                    />
                  ) : null}
                  <p>This removes it from the Google Business listing. You cannot undo this.</p>
                </div>
                <div className="modal-footer">
                  <button type="button" className="btn btn-secondary" disabled={deleting} onClick={() => setPendingDelete(null)}>
                    Cancel
                  </button>
                  <button type="button" className="btn btn-primary" disabled={deleting} onClick={confirmRemove}>
                    {deleting ? 'Deleting…' : 'Yes'}
                  </button>
                </div>
              </div>
            </div>,
            document.body,
          )}
          {zoom && (
            <div className="gbp-lightbox" role="dialog" aria-modal="true" aria-label={zoom.label}>
              <button type="button" className="gbp-lightbox-close" aria-label="Close" onClick={() => setZoom(null)}>
                <i className="fa-solid fa-xmark" />
              </button>
              <img src={zoom.src} alt={zoom.label} />
            </div>
          )}
        </div>
      )}
    </>
  )
}
