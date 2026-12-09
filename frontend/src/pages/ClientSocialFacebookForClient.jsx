import { useCallback, useEffect, useState } from 'react'
import { useOutletContext, useSearchParams } from 'react-router-dom'
import Breadcrumbs from '../components/Breadcrumbs'
import ConnectionTabs from '../components/client-profile/ConnectionTabs'
import ProfileTabs from '../components/client-profile/ProfileTabs'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'

export default function ClientSocialFacebook() {
  const { client, clientId } = useOutletContext()
  const { token } = useAuth()
  const { toast } = useUI()
  const [searchParams, setSearchParams] = useSearchParams()

  const [loading, setLoading] = useState(true)
  const [connecting, setConnecting] = useState(false)
  const [config, setConfig] = useState(null)

  const [pagesLoading, setPagesLoading] = useState(false)
  const [pages, setPages] = useState([])
  const [selectingPage, setSelectingPage] = useState(false)

  const loadPages = useCallback(async () => {
    setPagesLoading(true)
    try {
      const { pages: nextPages } = await api.getFacebookPages(token, clientId)
      setPages(nextPages || [])
    } catch (err) {
      toast(`Failed to load Facebook pages: ${err.message}`, 'error')
    } finally {
      setPagesLoading(false)
    }
  }, [token, clientId, toast])

  const loadConfig = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.getFacebookConfig(token, clientId)
      setConfig(data)

      if (data?.connection?.connected && !data?.connection?.selected_page_id) {
        void loadPages()
      }
    } catch (err) {
      toast(`Failed to load Facebook config: ${err.message}`, 'error')
    } finally {
      setLoading(false)
    }
  }, [token, clientId, toast, loadPages])

  useEffect(() => {
    if (token && clientId) void loadConfig()
  }, [token, clientId, loadConfig])

  useEffect(() => {
    const status = searchParams.get('facebook_auth')
    if (!status) return
    if (status === 'success') toast('Facebook connected.', 'success')
    else if (status === 'missing_pages_read_engagement') {
      toast(
        'Facebook connected, but publishing permissions are incomplete. Please reconnect and approve all requested permissions.',
        'error',
      )
    } else toast('Facebook connection failed. Try again.', 'error')
    setSearchParams({}, { replace: true })
  }, [searchParams, setSearchParams, toast])

  async function handleConnect() {
    setConnecting(true)
    try {
      const data = await api.createFacebookConnectUrl(token, clientId)
      window.location.href = data.authorization_url
    } catch (err) {
      toast(err.message, 'error')
      setConnecting(false)
    }
  }

  async function handleDisconnect() {
    try {
      const data = await api.disconnectFacebook(token, clientId)
      setConfig(data)
      setPages([])
      toast('Facebook disconnected.', 'success')
    } catch (err) {
      toast(err.message, 'error')
    }
  }

  async function handleSelectPage(page) {
    setSelectingPage(true)
    try {
      const data = await api.selectFacebookPage(
        token,
        clientId,
        page.id,
        page.name,
        page.access_token,
      )
      setConfig(data)
      toast(`Selected page: ${page.name}`, 'success')
    } catch (err) {
      toast(`Failed to select page: ${err.message}`, 'error')
    } finally {
      setSelectingPage(false)
    }
  }

  const connected = !!config?.connection?.connected
  const selectedPageId = config?.connection?.selected_page_id
  const canConnect = Boolean(config?.app_id && config?.has_app_secret)

  function renderPagePicker({ allowChange }) {
    return (
      <>
        {allowChange ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ marginTop: '0.75rem' }}
            onClick={() => {
              void loadPages()
            }}
          >
            Change Page
          </button>
        ) : null}
        {pagesLoading ? <p style={{ marginTop: 8 }}>Loading pages…</p> : null}
        {!pagesLoading && pages.length > 0 ? (
          <div
            className="pages-list"
            style={{ marginTop: '0.75rem', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}
          >
            {pages.map((page) => (
              <div
                key={page.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  background: 'var(--bg-tertiary)',
                  padding: '0.5rem 1rem',
                  borderRadius: '4px',
                }}
              >
                <span>{page.name}</span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => handleSelectPage(page)}
                  disabled={selectingPage || page.id === selectedPageId}
                >
                  {page.id === selectedPageId ? 'Selected' : 'Select'}
                </button>
              </div>
            ))}
          </div>
        ) : null}
      </>
    )
  }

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
              { label: 'Facebook' },
            ]}
          />
          <h1>Facebook</h1>
          <p>Connect the Facebook Page Plug uses to publish.</p>
        </div>
        <div className="connection-status-pill">
          <span className={`status-dot ${connected && selectedPageId ? 'connected' : 'disconnected'}`} />
          {connected && selectedPageId ? 'Connected' : 'Not connected'}
        </div>
      </header>

      {loading ? (
        <div className="loading-overlay inline-loading">
          <div className="spinner-loader">
            <i className="fa-solid fa-spinner fa-spin" />
            <span>Loading Facebook settings…</span>
          </div>
        </div>
      ) : (
        <div className="social-settings-grid">
          <section className="card profile-form social-card">
            <div className="profile-section">
              <h2>Facebook Page</h2>

              {connected && selectedPageId ? (
                <div className="connected-account">
                  <div className="connected-account-icon" style={{ background: '#1877f2', color: '#fff' }}>
                    <i className="fa-brands fa-facebook-f" />
                  </div>
                  <div style={{ flex: 1 }}>
                    <h3>{config.connection.selected_page_name}</h3>
                    {config.connection.business_name ? (
                      <p>Business: {config.connection.business_name}</p>
                    ) : null}
                    <p>Connected via {config.connection.facebook_username}</p>
                    {renderPagePicker({ allowChange: true })}
                  </div>
                </div>
              ) : connected && !selectedPageId ? (
                <div className="connected-account">
                  <div className="connected-account-icon" style={{ background: '#1877f2', color: '#fff' }}>
                    <i className="fa-brands fa-facebook-f" />
                  </div>
                  <div style={{ flex: 1 }}>
                    <h3>Connected as {config.connection.facebook_username}</h3>
                    <p>Select a Facebook Page below to enable posting.</p>

                    {pagesLoading ? (
                      <p>Loading pages...</p>
                    ) : pages.length > 0 ? (
                      <div
                        className="pages-list"
                        style={{
                          marginTop: '1rem',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '0.5rem',
                        }}
                      >
                        {pages.map((page) => (
                          <div
                            key={page.id}
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              background: 'var(--bg-tertiary)',
                              padding: '0.5rem 1rem',
                              borderRadius: '4px',
                            }}
                          >
                            <span>{page.name}</span>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              onClick={() => handleSelectPage(page)}
                              disabled={selectingPage}
                            >
                              Select
                            </button>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p style={{ color: 'var(--error-text)', marginTop: '0.5rem' }}>
                        No pages found. Reconnect Facebook and share the Page in the Meta dialog.
                      </p>
                    )}

                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ marginTop: '1rem' }}
                      onClick={() => void loadPages()}
                    >
                      <i className="fa-solid fa-rotate-right" /> Refresh Pages
                    </button>
                  </div>
                </div>
              ) : (
                <p className="profile-section-desc">
                  Connect a Facebook account that manages the Page you want to publish from.
                </p>
              )}

              <div className="form-actions" style={{ marginTop: '1rem', gap: 8, display: 'flex', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleConnect}
                  disabled={connecting || !canConnect}
                >
                  <i className={`${connecting ? 'fa-solid fa-spinner fa-spin' : 'fa-brands fa-facebook'}`} />
                  {connected ? 'Reconnect Facebook' : 'Connect Facebook'}
                </button>
                {connected ? (
                  <button type="button" className="btn btn-danger" onClick={handleDisconnect}>
                    <i className="fa-solid fa-plug-circle-xmark" />
                    Disconnect Facebook
                  </button>
                ) : null}
              </div>
              {!canConnect ? (
                <p className="profile-section-desc" style={{ marginTop: 12 }}>
                  Facebook connect is temporarily unavailable. Please try again later or contact support.
                </p>
              ) : null}
            </div>
          </section>
        </div>
      )}
    </>
  )
}
