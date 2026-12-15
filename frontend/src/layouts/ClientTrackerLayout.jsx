import { useEffect, useMemo } from 'react'
import { Outlet, useNavigate, useParams } from 'react-router-dom'
import api from '../api'
import BrandLockup from '../components/BrandLockup'
import ConnectionExpiryBanner from '../components/ConnectionExpiryBanner'
import { NavItem, NavSection } from '../components/NavSection'
import { useAuth } from '../context/AuthContext'
import { isRosterEditor } from '../utils/clientHome'
import { useUI } from '../context/UIContext'

export default function ClientTrackerLayout() {
  const { clientId } = useParams()
  const { token, user, logout, patchUser } = useAuth()
  const { toast } = useUI()
  const navigate = useNavigate()
  const isEditor = isRosterEditor(user)

  const client = useMemo(() => {
    const found = (user?.clients || []).find((c) => c.id === clientId) || null
    if (found) return found
    if (isEditor && clientId) {
      return { id: clientId, name: 'Assigned work' }
    }
    return null
  }, [user?.clients, clientId, isEditor])

  useEffect(() => {
    if (!token || !clientId || isEditor) return
    let cancelled = false

    ;(async () => {
      try {
        if (user?.active_client_id !== clientId) {
          await api.selectClient(token, clientId)
          if (cancelled) return
        }
        patchUser({
          active_client_id: clientId,
          active_channel_id: null,
        })
      } catch (err) {
        if (!cancelled) {
          toast(err.message, 'error')
          navigate('/clients', { replace: true })
        }
      }
    })()

    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- sync only when client changes
  }, [token, clientId, isEditor])

  function handleLogout() {
    logout()
    navigate('/login')
  }

  const base = `/clients/${clientId}/tracker`

  return (
    <div className="dashboard">
      <aside className="sidebar card">
        <div className="sidebar-header">
          <BrandLockup subtitle="Tracker" />
        </div>

        <div className="user-profile">
          <div className="avatar">
            <i className="fa-solid fa-user" />
          </div>
          <div className="user-info">
            <h4>{user?.username || user?.email || 'User'}</h4>
            <p className="role">{isEditor ? 'Editor' : client?.name || 'Client'}</p>
          </div>
        </div>

        <nav className="sidebar-menu">
          <NavSection>
            <NavItem
              to={isEditor ? '/edit-tracker' : `/clients/${clientId}`}
              icon={<i className="fa-solid fa-arrow-left" />}
            >
              {isEditor ? 'Edit tracker' : 'Client Home'}
            </NavItem>
          </NavSection>

          {!isEditor && user?.type !== 'client' ? (
            <NavSection title="Tracker">
              <NavItem to={base} end icon={<i className="fa-solid fa-layer-group" />}>
                Default trackers
              </NavItem>
              <NavItem to={`${base}/custom`} icon={<i className="fa-solid fa-list-check" />}>
                Custom trackers
              </NavItem>
            </NavSection>
          ) : null}
        </nav>

        <div className="sidebar-footer">
          <button type="button" className="btn btn-danger btn-block" onClick={handleLogout}>
            <i className="fa-solid fa-right-from-bracket" /> Sign out
          </button>
        </div>
      </aside>

      <main className="main-content">
        <ConnectionExpiryBanner clientId={clientId} />
        <Outlet context={{ client, clientId, isEditor }} />
      </main>
    </div>
  )
}
