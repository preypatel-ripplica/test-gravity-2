import { Navigate, useNavigate } from 'react-router-dom'
import BrandLockup from '../components/BrandLockup'
import { useAuth } from '../context/AuthContext'

export default function ClientHome() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  if (user && user.type !== 'client') {
    return <Navigate to="/" replace />
  }

  const practice = (user?.clients || []).find((row) => row.is_active !== false) || user?.clients?.[0]

  function handleLogout() {
    logout()
    navigate('/login', { replace: true })
  }

  return (
    <div className="dashboard">
      <aside className="sidebar sidebar-compact card">
        <div className="sidebar-header">
          <BrandLockup subtitle="Client" />
        </div>
        <div className="user-profile">
          <div className="avatar">
            <i className="fa-solid fa-user" />
          </div>
          <div className="user-info">
            <h4>{user?.name || user?.email || 'Client'}</h4>
            <p className="role">{practice?.name || 'Client'}</p>
          </div>
        </div>
        <div className="sidebar-footer">
          <button type="button" className="btn btn-danger btn-block" onClick={handleLogout}>
            <i className="fa-solid fa-right-from-bracket" /> Sign out
          </button>
        </div>
      </aside>
      <main className="main-content">
        <header className="content-header">
          <div className="greeting">
            <p className="page-kicker">Client</p>
            <h1>{practice?.name || 'Your account'}</h1>
            <p>You are signed in as a client. The internal workspace stays on staff logins.</p>
          </div>
        </header>
      </main>
    </div>
  )
}
