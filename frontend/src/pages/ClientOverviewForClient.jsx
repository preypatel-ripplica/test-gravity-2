import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import api from '../api'
import AnalyticsPanel from '../components/AnalyticsPanel'
import CustomSelect from '../components/CustomSelect'
import InstagramAnalyticsDashboard from '../components/ClientInstagramAnalyticsDashboard'
import SourceSwitcher from '../components/SourceSwitcher'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'

function allYoutubeMeta(channels) {
  return {
    id: 'all',
    title: 'All Channels Consolidated',
    description: `Aggregated data for ${channels.length} YouTube channel(s).`,
    subscriber_count: channels.reduce((sum, ch) => sum + Number(ch.subscriber_count || 0), 0),
    view_count: channels.reduce((sum, ch) => sum + Number(ch.view_count || 0), 0),
    video_count: channels.reduce((sum, ch) => sum + Number(ch.video_count || 0), 0),
  }
}

export default function ClientOverview() {
  const { token } = useAuth()
  const { toast } = useUI()
  const { client, clientId, channels, loadingChannels } = useOutletContext()
  const [searchParams, setSearchParams] = useSearchParams()
  const [source, setSource] = useState('instagram')
  const [instagramConnected, setInstagramConnected] = useState(null)
  const [instagramAccount, setInstagramAccount] = useState(null)
  const [selectedYoutubeId, setSelectedYoutubeId] = useState('all')
  const [selectedInstagramId, setSelectedInstagramId] = useState('all')
  const [setupCue, setSetupCue] = useState(false)

  const [channelMeta, setChannelMeta] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (searchParams.get('setup') !== 'connected') return
    setSetupCue(true)
    toast('Accounts connected. Review analytics or create a post.', 'success')
    const next = new URLSearchParams(searchParams)
    next.delete('setup')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams, toast])

  const buildMeta = useCallback(async () => {
    if (!token || !clientId) return
    if (!channels?.length) {
      setChannelMeta(null)
      return
    }
    setLoading(true)
    try {
      if (selectedYoutubeId === 'all') {
        setChannelMeta(allYoutubeMeta(channels))
      } else {
        const ch = channels.find((row) => row.id === selectedYoutubeId)
        setChannelMeta(
          ch
            ? {
                id: ch.id,
                title: ch.title,
                description: ch.description || '',
                subscriber_count: Number(ch.subscriber_count || 0),
                view_count: Number(ch.view_count || 0),
                video_count: Number(ch.video_count || 0),
              }
            : allYoutubeMeta(channels),
        )
      }
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }, [token, clientId, channels, selectedYoutubeId, toast])

  useEffect(() => {
    if (!loadingChannels) buildMeta()
  }, [loadingChannels, buildMeta])

  useEffect(() => {
    if (!token || !clientId) return
    let cancelled = false
    ;(async () => {
      try {
        const data = await api.getInstagramConfig(token, clientId)
        if (cancelled) return
        const connection = data?.connection || {}
        if (connection.connected && connection.instagram_user_id) {
          setInstagramAccount({
            id: connection.instagram_user_id,
            username: connection.instagram_username || connection.instagram_user_id,
          })
          setInstagramConnected(true)
        } else {
          setInstagramAccount(null)
          setInstagramConnected(false)
        }
      } catch {
        if (!cancelled) {
          setInstagramAccount(null)
          setInstagramConnected(false)
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [token, clientId])

  const youtubeOptions = useMemo(
    () => [
      { value: 'all', label: 'All channels' },
      ...(channels || []).map((ch) => ({ value: ch.id, label: ch.title || ch.id })),
    ],
    [channels],
  )
  const instagramOptions = useMemo(() => {
    const options = [{ value: 'all', label: 'All accounts' }]
    if (instagramAccount) {
      options.push({
        value: instagramAccount.id,
        label: `@${instagramAccount.username}`,
      })
    }
    return options
  }, [instagramAccount])

  const hasChannels = channels?.length > 0
  return (
    <>
      {setupCue ? (
        <div className="card" style={{ marginBottom: 16, padding: '14px 16px' }}>
          <strong>Connected — next steps</strong>
          <p className="mut" style={{ margin: '6px 0 10px' }}>
            Review Instagram insights below, or create a static post to publish.
          </p>
          <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setSource('instagram')}>
              View Instagram analytics
            </button>
            <Link className="btn btn-secondary btn-sm" to={`/clients/${clientId}/social/generate`}>
              Create a post
            </Link>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSetupCue(false)}>
              Dismiss
            </button>
          </div>
        </div>
      ) : null}
      <div className="source-switcher-row">
        <SourceSwitcher value={source} onChange={setSource} ariaLabel="Analytics source" />
        {source === 'youtube' && hasChannels ? (
          <div className="filter-group">
            <label htmlFor="analytics-channel-filter">Channel</label>
            <CustomSelect
              id="analytics-channel-filter"
              className="filter-select"
              value={selectedYoutubeId}
              ariaLabel="YouTube channel"
              onChange={setSelectedYoutubeId}
              options={youtubeOptions}
            />
          </div>
        ) : null}
        {source === 'instagram' && instagramConnected !== false ? (
          <div className="filter-group">
            <label htmlFor="analytics-instagram-filter">Account</label>
            <CustomSelect
              id="analytics-instagram-filter"
              className="filter-select"
              value={selectedInstagramId}
              ariaLabel="Instagram account"
              onChange={setSelectedInstagramId}
              options={instagramOptions}
            />
          </div>
        ) : null}
      </div>

      {source === 'instagram' ? (
        instagramConnected === false ? (
          <div className="connect-prompt-container card animate-fade-in">
            <div className="prompt-illustration">
              <i className="fa-brands fa-instagram illustration-icon" />
            </div>
            <h2>Connect Instagram</h2>
            <p>Instagram analytics uses the account linked in Connections.</p>
            <Link to={`/clients/${clientId}/profile/connections/instagram`} className="btn btn-primary btn-lg">
              <i className="fa-brands fa-instagram" /> Open Connections
            </Link>
          </div>
        ) : (
        <InstagramAnalyticsDashboard
          embedded
          showDisconnect={false}
          fetchAnalytics={(range) => api.instagramAnalytics(token, clientId, range)}
          fetchInsights={(range) => api.instagramAnalyticsInsights(token, clientId, range)}
          onLoaded={(data) => {
            setInstagramConnected(Boolean(data?.instagram_connected || data?.token_expired))
            if (data?.token_expired) {
              window.dispatchEvent(new CustomEvent('connection-expired', {
                detail: {
                  platform: 'instagram',
                  message: 'Instagram token expired.',
                  reconnect_path: `/clients/${clientId}/profile/connections/instagram`,
                },
              }))
            }
          }}
        />
        )
      ) : (
        <>
      {(loading || loadingChannels) && (
        <div className="loading-overlay inline-loading">
          <div className="spinner-loader">
            <i className="fa-solid fa-spinner fa-spin" />
            <span>Analyzing channel stats...</span>
          </div>
        </div>
      )}

      {!loading && !loadingChannels && !hasChannels && (
        <div className="connect-prompt-container card animate-fade-in">
          <div className="prompt-illustration">
            <i className="fa-brands fa-youtube illustration-icon red-icon" />
          </div>
          <h2>No channels linked yet</h2>
          <p>
            Link YouTube channels for <strong>&quot;{client?.name}&quot;</strong> in Client Profile →
            Connections.
          </p>
          <Link to={`/clients/${clientId}/profile/connections/youtube`} className="btn btn-primary btn-lg">
            <i className="fa-brands fa-youtube" /> Open Connections
          </Link>
        </div>
      )}

      {!loading && !loadingChannels && hasChannels && channelMeta && (
        <AnalyticsPanel
          token={token}
          clientId={clientId}
          channelId={selectedYoutubeId === 'all' ? 'all' : selectedYoutubeId}
          channelMeta={channelMeta}
        />
      )}
        </>
      )}
    </>
  )
}
