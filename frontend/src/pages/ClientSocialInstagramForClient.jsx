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
  const [connecting, setConnecting] = useState(false)
  const [config, setConfig] = useState(null)

  const loadConfig = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.getInstagramConfig(token, clientId)
      setConfig(data)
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
                    <p>Ready for publishing and analytics.</p>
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
                  Instagram connect is temporarily unavailable. Please try again later or contact support.
                </p>
              ) : null}
            </div>
          </section>
        </div>
      )}
    </>
  )
}
