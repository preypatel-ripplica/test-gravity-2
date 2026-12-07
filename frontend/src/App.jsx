import { useEffect, useRef } from 'react'
import {
  Navigate,
  Route,
  Routes,
  useNavigate,
  useParams,
  useSearchParams,
} from 'react-router-dom'
import { useAuth } from './context/AuthContext'
import { useUI } from './context/UIContext'
import { DOMAINS, hasAnyDomainAccess, hasDomainAccess, TRACKER_DOMAINS } from './utils/access'
import { clientWorkspacePath, homeFor } from './utils/clientHome'
import SignupPage from './pages/SignupPage'
import VerifyEmailPage from './pages/VerifyEmailPage'
import SetupPage from './pages/SetupPage'
import DataDeletionPage from './pages/DataDeletionPage'
import { PrivacyPage, TermsPage } from './pages/LegalPage'
import PublicSharedVideo from './pages/PublicSharedVideo'
import AppShell from './layouts/AppShell'
import ChannelLayout from './layouts/ChannelLayout'
import ClientHomeLayout from './layouts/ClientHomeLayout'
import GbpLayout from './layouts/GbpLayout'
import ClientLayout from './layouts/ClientLayout'
import SocialMediaLayout from './layouts/SocialMediaLayout'
import WebsiteLayout from './layouts/WebsiteLayout'
import AdminDashboard from './pages/AdminDashboard'
import ChannelOverview from './pages/ChannelOverview'
import ChannelSettings from './pages/ChannelSettings'
import ChannelVideos from './pages/ChannelVideos'
import ClientHub from './pages/ClientHub'
import ClientGbpConnection from './pages/ClientGbpConnection'
import ClientGbpLocations from './pages/ClientGbpLocations'
import ClientGbpMedia from './pages/ClientGbpMedia'
import ClientGbpOptimize from './pages/ClientGbpOptimize'
import ClientGbpOverview from './pages/ClientGbpOverview'
import ClientGbpPerformance from './pages/ClientGbpPerformance'
import ClientGbpPosts from './pages/ClientGbpPosts'
import ClientGbpProfile from './pages/ClientGbpProfile'
import ClientGbpReviews from './pages/ClientGbpReviews'
import ClientOverview from './pages/ClientOverview'
import ClientOverviewForClient from './pages/ClientOverviewForClient'
import ClientSettings from './pages/ClientSettings'
import ClientProfileLayout from './layouts/ClientProfileLayout'
import ClientTrackerLayout from './layouts/ClientTrackerLayout'
import ClientDoctorReference from './pages/ClientDoctorReference'
import ClientPracticeDetails from './pages/ClientPracticeDetails'
import ClientDeliverables from './pages/ClientDeliverables'
import ClientCredentials from './pages/ClientCredentials'
import ClientExampleScripts from './pages/ClientExampleScripts'
import ClientAccess from './pages/ClientAccess'
import ClientContent from './pages/ClientContent'
import ClientVideoCalendar from './pages/ClientVideoCalendar'
import ClientContentPlan from './pages/ClientContentPlan'
import ClientReportDetail from './pages/ClientReportDetail'
import ClientReports from './pages/ClientReports'
import ClientScripts from './pages/ClientScripts'
import ClientPostVideo from './pages/ClientPostVideo'
import ClientSocialGenerate from './pages/ClientSocialGenerate'
import ClientSocialSchedule from './pages/ClientSocialSchedule'
import ClientStaticContent from './pages/ClientStaticContent'
import ClientStaticCalendar from './pages/ClientStaticCalendar'
import ClientSocialInstagram from './pages/ClientSocialInstagram'
import ClientSocialFacebook from './pages/ClientSocialFacebook'
import ClientSocialInstagramForClient from './pages/ClientSocialInstagramForClient'
import ClientSocialFacebookForClient from './pages/ClientSocialFacebookForClient'
import ClientYoutubeConnection from './pages/ClientYoutubeConnection'
import ClientPostingMix from './pages/ClientPostingMix'
import ClientSocialFestivals from './pages/ClientSocialFestivals'
import WebsiteOverview from './pages/WebsiteOverview'
import WebsiteCollections from './pages/WebsiteCollections'
import WebsiteEntries from './pages/WebsiteEntries'
import WebsiteMedia from './pages/WebsiteMedia'
import WebsiteReports from './pages/WebsiteReports'
import WebsiteDeployment from './pages/WebsiteDeployment'
import ClientWeeklyTracker from './pages/ClientWeeklyTracker'
import ClientCustomTracker from './pages/ClientCustomTracker'
import PocWeeklyTracker from './pages/PocWeeklyTracker'
import EditTracker from './pages/EditTracker'
import EditTrackerSettings from './pages/EditTrackerSettings'
import ClientVideos from './pages/ClientVideos'
import ClientsIndex from './pages/ClientsIndex'
import ClientHome from './pages/ClientHome'
import LoginPage from './pages/LoginPage'
import PlugRoot from './plug/PlugRoot'
import BotRoot from './bot/BotRoot'

function RequireAuth({ children }) {
  const { token, user, loading } = useAuth()

  // Token alone is enough to stay in-app during backend blips; profile hydrate
  // can lag without bouncing the user to /login (Ripplica-style sticky session).
  if (token && !user && loading) {
    return (
      <div className="login-page">
        <div className="login-body">
          <p className="text-muted">Loading...</p>
        </div>
      </div>
    )
  }

  if (!token) {
    return <Navigate to="/login" replace />
  }

  if (!user) {
    return (
      <div className="login-page">
        <div className="login-body">
          <p className="text-muted">Reconnecting…</p>
        </div>
      </div>
    )
  }

  return children
}

function HomeRedirect() {
  const { user } = useAuth()
  return <Navigate to={homeFor(user)} replace />
}

function EditorSettingsGuard({ children }) {
  const { user } = useAuth()
  if (user?.type === 'editor') {
    return <Navigate to="/edit-tracker" replace />
  }
  return children
}

function InternalOnly({ children }) {
  const { user } = useAuth()
  if (user?.type === 'client') {
    return <Navigate to={clientWorkspacePath(user) || '/client'} replace />
  }
  if (user?.type === 'editor') {
    return <Navigate to="/edit-tracker" replace />
  }
  return children
}

function OAuthSuccessHandler() {
  const { token, refreshUser } = useAuth()
  const { toast } = useUI()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const handled = useRef(false)

  useEffect(() => {
    if (searchParams.get('google_auth') !== 'success' || handled.current) return
    handled.current = true

    ;(async () => {
      const me = token ? await refreshUser() : null
      toast('YouTube channel linked successfully!', 'success')
      setSearchParams({}, { replace: true })
      navigate(
        me?.setup_complete === false
          ? '/setup'
          : me?.active_client_id
            ? `/clients/${me.active_client_id}/profile/connections/youtube`
            : homeFor(me),
        { replace: true },
      )
    })()
  }, [searchParams, token, refreshUser, toast, setSearchParams, navigate])

  return null
}

function GbpOAuthSuccessHandler() {
  const { toast } = useUI()
  const [searchParams, setSearchParams] = useSearchParams()
  const handled = useRef(false)

  useEffect(() => {
    if (searchParams.get('gbp_auth') !== 'success' || handled.current) return
    handled.current = true
    toast('Google Business Profile connected. Choose the locations to manage.', 'success')
    const next = new URLSearchParams(searchParams)
    next.delete('gbp_auth')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams, toast])

  return null
}

function ClientEntry() {
  const { user } = useAuth()
  if (user?.type !== 'client') {
    return <Navigate to="/" replace />
  }
  const path = clientWorkspacePath(user)
  if (path) return <Navigate to={path} replace />
  return <ClientHome />
}

function ClientIdGuard({ children }) {
  const { clientId } = useParams()
  const { user } = useAuth()
  if (user?.type === 'client' && user.setup_complete === false) {
    return <Navigate to="/setup" replace />
  }
  if (user?.type === 'client') {
    const rows = user.clients
    if (Array.isArray(rows)) {
      const path = clientWorkspacePath(user)
      if (!path) return <Navigate to="/client" replace />
      if (clientId !== path.split('/').pop()) return <Navigate to={path} replace />
    }
    return children
  }
  if (user?.type === 'editor') {
    return children
  }
  const exists = (user?.clients || []).some((c) => c.id === clientId)
  if (user?.clients && !exists) {
    return <Navigate to="/clients" replace />
  }
  return children
}

function DomainGuard({ domain, children }) {
  const { clientId } = useParams()
  const { user } = useAuth()
  if (user?.type === 'editor') {
    return <Navigate to="/edit-tracker" replace />
  }
  const client = (user?.clients || []).find((c) => c.id === clientId)
  if (user?.clients && client && !hasDomainAccess(client, domain)) {
    return <Navigate to={`/clients/${clientId}`} replace />
  }
  return children
}

function AnyDomainGuard({ domains, children }) {
  const { clientId } = useParams()
  const { user } = useAuth()
  if (user?.type === 'editor') {
    return <Navigate to="/edit-tracker" replace />
  }
  const client = (user?.clients || []).find((c) => c.id === clientId)
  if (user?.clients && client && !hasAnyDomainAccess(client, domains)) {
    return <Navigate to={`/clients/${clientId}`} replace />
  }
  return children
}

function RedirectToKeywords() {
  const { clientId } = useParams()
  return <Navigate to={`/clients/${clientId}/profile/keywords`} replace />
}

function RedirectToPreferences() {
  const { clientId } = useParams()
  return <Navigate to={`/clients/${clientId}/profile/preferences`} replace />
}

function RedirectToClientTracker() {
  const { clientId } = useParams()
  return <Navigate to={`/clients/${clientId}/tracker`} replace />
}

function RedirectToInstagramConnection() {
  const { clientId } = useParams()
  return <Navigate to={`/clients/${clientId}/profile/connections/instagram`} replace />
}

function RedirectToFacebookConnection() {
  const { clientId } = useParams()
  return <Navigate to={`/clients/${clientId}/profile/connections/facebook`} replace />
}

function RedirectToClientCustomTracker() {
  const { clientId } = useParams()
  return <Navigate to={`/clients/${clientId}/tracker/custom`} replace />
}

function WebsiteCollectionEntriesRedirect() {
  const { clientId, collectionId } = useParams()
  const qs = collectionId ? `?collection=${encodeURIComponent(collectionId)}` : ''
  return <Navigate to={`/clients/${clientId}/website/entries${qs}`} replace />
}

function forClientUser(ClientPage, InternalPage) {
  return function TypeGatedPage(props) {
    const { user } = useAuth()
    if (user?.type === 'client') return <ClientPage {...props} />
    return <InternalPage {...props} />
  }
}

const VideosHome = forClientUser(ClientOverviewForClient, ClientOverview)
const SocialGenerateHome = forClientUser(ClientStaticContent, ClientSocialGenerate)
const SocialScheduleHome = forClientUser(ClientStaticCalendar, ClientSocialSchedule)
const InstagramConnectionHome = forClientUser(ClientSocialInstagramForClient, ClientSocialInstagram)
const FacebookConnectionHome = forClientUser(ClientSocialFacebookForClient, ClientSocialFacebook)

function ClientOnlyRoute({ children }) {
  const { user } = useAuth()
  const { clientId } = useParams()
  if (user?.type !== 'client') {
    return <Navigate to={`/clients/${clientId}/videos`} replace />
  }
  return children
}

export default function App() {
  return (
    <>
      <OAuthSuccessHandler />
      <GbpOAuthSuccessHandler />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/signup" element={<SignupPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="/data-deletion" element={<DataDeletionPage />} />
        <Route path="/share/v/:token" element={<PublicSharedVideo />} />
        <Route
          path="/setup"
          element={
            <RequireAuth>
              <SetupPage />
            </RequireAuth>
          }
        />
        <Route
          path="/client"
          element={
            <RequireAuth>
              <ClientEntry />
            </RequireAuth>
          }
        />
        <Route path="/admin" element={<AdminDashboard />} />
        <Route path="/plug/*" element={<PlugRoot />} />
        <Route path="/bot/*" element={<BotRoot />} />

        <Route
          path="/"
          element={
            <RequireAuth>
              <HomeRedirect />
            </RequireAuth>
          }
        />

        <Route
          element={
            <RequireAuth>
              <AppShell />
            </RequireAuth>
          }
        >
          <Route
            path="/clients"
            element={
              <InternalOnly>
                <ClientsIndex />
              </InternalOnly>
            }
          />
          <Route
            path="/tracker"
            element={
              <InternalOnly>
                <PocWeeklyTracker />
              </InternalOnly>
            }
          />
          <Route path="/edit-tracker" element={<EditTracker />} />
          <Route
            path="/edit-tracker/settings"
            element={
              <EditorSettingsGuard>
                <EditTrackerSettings />
              </EditorSettingsGuard>
            }
          />
          <Route path="/tracker/:clientId" element={<Navigate to="/tracker" replace />} />
          <Route path="/tracker/:clientId/custom" element={<Navigate to="/tracker" replace />} />
        </Route>

        <Route
          path="/clients/:clientId"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <ClientHomeLayout />
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<ClientHub />} />
        </Route>

        <Route
          path="/clients/:clientId/videos"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <DomainGuard domain={DOMAINS.VIDEOS}>
                  <ClientLayout />
                </DomainGuard>
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<VideosHome />} />
          <Route
            path="content"
            element={
              <ClientOnlyRoute>
                <ClientContent view="new" />
              </ClientOnlyRoute>
            }
          />
          <Route
            path="calendar"
            element={
              <ClientOnlyRoute>
                <ClientVideoCalendar />
              </ClientOnlyRoute>
            }
          />
          <Route path="library" element={<ClientVideos />} />
          <Route path="post" element={<ClientPostVideo />} />
          <Route path="content-plan" element={<ClientContentPlan />} />
          <Route path="tracker" element={<RedirectToClientTracker />} />
          <Route path="tracker/custom" element={<RedirectToClientCustomTracker />} />
          <Route path="reports" element={<ClientReports />} />
          <Route path="reports/:reportId" element={<ClientReportDetail />} />
          <Route path="scripts" element={<ClientScripts />} />
          <Route path="settings" element={<RedirectToKeywords />} />
          <Route path="channels/:channelId" element={<ChannelLayout />}>
            <Route index element={<ChannelOverview />} />
            <Route path="library" element={<ChannelVideos />} />
            <Route path="settings" element={<ChannelSettings />} />
          </Route>
        </Route>

        <Route
          path="/clients/:clientId/tracker"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <AnyDomainGuard domains={TRACKER_DOMAINS}>
                  <ClientTrackerLayout />
                </AnyDomainGuard>
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<ClientWeeklyTracker />} />
          <Route path="custom" element={<ClientCustomTracker />} />
        </Route>

        <Route
          path="/clients/:clientId/profile"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <ClientProfileLayout />
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<Navigate to="practice" replace />} />
          <Route path="practice" element={<ClientPracticeDetails />} />
          <Route path="preferences" element={<ClientDoctorReference />} />
          <Route path="doctor-reference" element={<RedirectToPreferences />} />
          <Route path="deliverables" element={<ClientDeliverables />} />
          <Route path="connections" element={<Navigate to="youtube" replace />} />
          <Route path="connections/youtube" element={<ClientYoutubeConnection />} />
          <Route path="connections/instagram" element={<InstagramConnectionHome />} />
          <Route path="connections/facebook" element={<FacebookConnectionHome />} />
          <Route path="connections/posting-mix" element={<ClientPostingMix />} />
          <Route path="keywords" element={<ClientSettings />} />
          <Route path="youtube-settings" element={<RedirectToKeywords />} />
          <Route path="script-references" element={<ClientExampleScripts />} />
          <Route path="credentials" element={<ClientCredentials />} />
          <Route path="access" element={<ClientAccess />} />
        </Route>

        <Route
          path="/clients/:clientId/social"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <DomainGuard domain={DOMAINS.SOCIALMEDIA}>
                  <SocialMediaLayout />
                </DomainGuard>
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<Navigate to="generate" replace />} />
          <Route path="instagram" element={<RedirectToInstagramConnection />} />
          <Route path="facebook" element={<RedirectToFacebookConnection />} />
          <Route path="generate" element={<SocialGenerateHome />} />
          <Route path="schedule" element={<SocialScheduleHome />} />
          <Route path="festivals" element={<ClientSocialFestivals />} />
        </Route>

        <Route
          path="/clients/:clientId/website"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <DomainGuard domain={DOMAINS.WEBSITE}>
                  <WebsiteLayout />
                </DomainGuard>
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<WebsiteOverview />} />
          <Route path="collections" element={<WebsiteCollections />} />
          <Route
            path="collections/:collectionId"
            element={<WebsiteCollectionEntriesRedirect />}
          />
          <Route path="entries" element={<WebsiteEntries />} />
          <Route path="media" element={<WebsiteMedia />} />
          <Route path="reports" element={<WebsiteReports />} />
          <Route path="deployment" element={<WebsiteDeployment />} />
        </Route>

        <Route
          path="/clients/:clientId/gbp"
          element={
            <RequireAuth>
              <ClientIdGuard>
                <GbpLayout />
              </ClientIdGuard>
            </RequireAuth>
          }
        >
          <Route index element={<ClientGbpOverview />} />
          <Route path="optimize" element={<ClientGbpOptimize />} />
          <Route path="profile" element={<ClientGbpProfile />} />
          <Route path="reviews" element={<ClientGbpReviews />} />
          <Route path="posts" element={<ClientGbpPosts />} />
          <Route path="media" element={<ClientGbpMedia />} />
          <Route path="performance" element={<ClientGbpPerformance />} />
          <Route path="locations" element={<ClientGbpLocations />} />
          <Route path="connection" element={<ClientGbpConnection />} />
        </Route>

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  )
}
