import { useCallback, useEffect, useState } from 'react'
import { useOutletContext, useSearchParams } from 'react-router-dom'
import Breadcrumbs from '../components/Breadcrumbs'
import ConnectionTabs from '../components/client-profile/ConnectionTabs'
import ProfileTabs from '../components/client-profile/ProfileTabs'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'

export default function ClientSocialInstagram() {
  const { client, clientId } = useOutletContext()
  const { token } = useAuth()
  const { toast, confirm } = useUI()
  const [searchParams, setSearchParams] = useSearchParams()

  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [connecting, setConnecting] = useState(false)
  const [config, setConfig] = useState(null)
  const [form, setForm] = useState({ app_id: '', app_secret: '' })
  const [showAdvanced, setShowAdvanced] = useState(false)

  const loadConfig = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.getInstagramConfig(token, clientId)
      setConfig(data)
      setForm({
        app_id: data.uses_platform_app ? '' : data.app_id || '',
        app_secret: '',
      })
      if (!data.uses_platform_app && data.app_id) setShowAdvanced(true)
    } catch (err) {
      toast(`Failed to load Instagram config: ${err.message}`, 'error')
    } finally {
      setLoading(false)
    }
  }, [token, clientId, toast])

  useEffect(() => {
    if (token && clientId) void loadConfig()
  }, [token, clientId, loadConfig])

  useEffect(() => {
    const status = searchParams.get('instagram_auth')
    if (!status) return
    if (status === 'success') toast('Instagram connected.', 'success')
    else toast('Instagram connection failed. Try again.', 'error')
    setSearchParams({}, { replace: true })
  }, [searchParams, setSearchParams, toast])

  async function handleSave(event) {
    event.preventDefault()
    setSaving(true)
    try {
      const data = await api.saveInstagramConfig(token, clientId, form)
      setConfig(data)
      setForm({
        app_id: data.uses_platform_app ? '' : data.app_id || '',
        app_secret: '',
      })
      toast('Instagram app configuration saved.', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  async function handleConnect() {
    setConnecting(true)
    try {
      const data = await api.createInstagramConnectUrl(token, clientId)
      window.location.href = data.authorization_url
    } catch (err) {
      toast(err.message, 'error')
      setConnecting(false)
    }
  }

  async function handleDisconnect() {
    const ok = await confirm({
      title: 'Disconnect Instagram?',
      message: 'Plug will stop publishing and reading insights for this account until you connect again.',
      isDanger: true,
    })
    if (!ok) return
    try {
      const data = await api.disconnectInstagram(token, clientId)
      setConfig(data)
      toast('Instagram disconnected.', 'success')
    } catch (err) {
      toast(err.message, 'error')
    }
  }

  async function copyCallback() {
    const value = config?.redirect_uri || ''
    if (!value) return
    await navigator.clipboard.writeText(value)
    toast('Callback URL copied.', 'success')
  }

  const connected = !!config?.connection?.connected
  const canConnect = Boolean(config?.app_id && config?.has_app_secret)

  return (
    <>
      <ProfileTabs clientId={clientId} />
      <ConnectionTabs clientId={clientId} />

      <header className="content-header">
        <div className="greeting">
          <Breadcrumbs
            items={[
              { label: 'Clients', to: '/clients' },
              { label: client?.name || 'Client', to: `/clients/${clientId}` },
              { label: 'Connections' },
              { label: 'Instagram' },
            ]}
          />
          <h1>Instagram</h1>
          <p>Connect the Instagram account Plug uses to publish and show insights.</p>
        </div>
        <div className="connection-status-pill">
          <span className={`status-dot ${connected ? 'connected' : 'disconnected'}`} />
          {connected ? 'Connected' : 'Not connected'}
        </div>
      </header>

      {loading ? (
        <div className="loading-overlay inline-loading">
          <div className="spinner-loader">
            <i className="fa-solid fa-spinner fa-spin" />
            <span>Loading Instagram settings…</span>
          </div>
        </div>
      ) : (
        <div className="social-settings-grid">
          <section className="card profile-form social-card">
            <div className="profile-section">
              <h2>Instagram Account</h2>
              {connected ? (
                <div className="connected-account">
                  <div className="connected-account-icon">
                    <i className="fa-brands fa-instagram" />
                  </div>
                  <div>
                    <h3>@{config.connection.instagram_username || 'instagram'}</h3>
                    <p>Instagram User ID: {config.connection.instagram_user_id}</p>
                    {config.connection.token_expires_at && (
                      <p>Token expires: {new Date(config.connection.token_expires_at).toLocaleString()}</p>
                    )}
                  </div>
                </div>
              ) : (
                <p className="profile-section-desc">
                  Connect an Instagram Professional (Business or Creator) account. Plug uses this for
                  publishing and analytics.
                </p>
              )}
              <div className="form-actions" style={{ marginTop: '1rem', gap: 8, display: 'flex', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleConnect}
                  disabled={connecting || !canConnect}
                >
                  <i className={`${connecting ? 'fa-solid fa-spinner fa-spin' : 'fa-brands fa-instagram'}`} />
                  {connected ? 'Reconnect Instagram' : 'Connect Instagram'}
                </button>
                {connected ? (
                  <button type="button" className="btn btn-danger" onClick={handleDisconnect}>
                    <i className="fa-solid fa-plug-circle-xmark" />
                    Disconnect Instagram
                  </button>
                ) : null}
              </div>
              {!canConnect ? (
                <p className="profile-section-desc" style={{ marginTop: 12 }}>
                  Platform Meta app credentials are missing. Set PLUG_META_APP_ID and PLUG_META_APP_SECRET, or add a
                  client app under Advanced.
                </p>
              ) : config?.uses_platform_app ? (
                <p className="profile-section-desc" style={{ marginTop: 12 }}>
                  Using the platform Meta app (App ID {config.app_id}).
                </p>
              ) : null}
            </div>
          </section>

          <form className="card profile-form social-card" onSubmit={handleSave}>
            <section className="profile-section">
              <h2>Advanced app override</h2>
              <p className="profile-section-desc">
                Optional. Leave blank to use the platform Meta app. Only needed if this client must use a
                different Instagram app.
              </p>
              {!showAdvanced ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowAdvanced(true)}>
                  Show advanced
                </button>
              ) : (
                <>
                  <div className="input-grid">
                    <label className="input-group">
                      <span>Instagram App ID</span>
                      <input
                        value={form.app_id}
                        onChange={(event) => setForm((prev) => ({ ...prev, app_id: event.target.value }))}
                        placeholder="1234567890"
                      />
                    </label>
                    <label className="input-group">
                      <span>Instagram App Secret</span>
                      <input
                        type="password"
                        value={form.app_secret}
                        onChange={(event) =>
                          setForm((prev) => ({ ...prev, app_secret: event.target.value }))
                        }
                        placeholder={config?.has_app_secret ? 'Saved. Enter only to replace.' : 'App secret'}
                      />
                    </label>
                  </div>

                  <div className="callback-box">
                    <div>
                      <span>OAuth Callback URL</span>
                      <strong>{config?.redirect_uri}</strong>
                    </div>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={copyCallback}>
                      <i className="fa-solid fa-copy" /> Copy
                    </button>
                  </div>

                  <div className="form-actions">
                    <button type="submit" className="btn btn-primary" disabled={saving || !form.app_id.trim()}>
                      <i className={`fa-solid ${saving ? 'fa-spinner fa-spin' : 'fa-floppy-disk'}`} />
                      {saving ? 'Saving…' : 'Save override'}
                    </button>
                  </div>
                </>
              )}
            </section>
          </form>
        </div>
      )}
    </>
  )
}
