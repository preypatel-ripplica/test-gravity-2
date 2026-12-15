import { useEffect, useState } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import PlugMark from '../plug/components/PlugMark'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'
import { clientWorkspacePath } from '../utils/clientHome'
import { PLANS, isCreatorPlan, planKey } from '../utils/plans'

const STEPS = ['Details', 'YouTube', 'Instagram', 'Facebook']

export default function SetupPage() {
  const { token, user, loading, refreshUser } = useAuth()
  const { toast } = useUI()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const client = (user?.clients || []).find((row) => row?.id) || null
  const clientId = client?.id || ''
  const [step, setStep] = useState(0)
  const [name, setName] = useState('')
  const [plan, setPlan] = useState('doctor_organic')
  const [specialty, setSpecialty] = useState('')
  const [website, setWebsite] = useState('')
  const [designation, setDesignation] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [links, setLinks] = useState({
    youtube: false,
    instagram: false,
    facebook: false,
    instagramUsername: '',
    facebookUsername: '',
    facebookPage: '',
  })

  useEffect(() => {
    if (!client) return
    setName(client.name || user?.name || '')
    setPlan(planKey(client))
    setSpecialty(client.specialty || client.niche || '')
    setWebsite(client.website_url || '')
    setDesignation(client.designation || '')
  }, [client, user?.name])

  useEffect(() => {
    const ig = searchParams.get('instagram_auth')
    const fb = searchParams.get('facebook_auth')
    const stepParam = searchParams.get('step')
    if (!ig && !fb && stepParam == null) return

    if (stepParam != null && !Number.isNaN(Number(stepParam))) {
      setStep(Math.max(0, Math.min(3, Number(stepParam))))
    } else if (ig) {
      setStep(2)
    } else if (fb) {
      setStep(3)
    }

    if (ig === 'success') toast('Instagram connected.', 'success')
    else if (ig) toast('Instagram connection failed. Try again.', 'error')
    if (fb === 'success') toast('Facebook connected.', 'success')
    else if (fb === 'missing_pages_read_engagement') {
      toast(
        'Facebook needs pages_read_engagement for publish. Add it to the Login configuration, then reconnect.',
        'error',
      )
    } else if (fb) toast('Facebook connection failed. Try again.', 'error')

    setSearchParams({}, { replace: true })
  }, [searchParams, setSearchParams, toast])

  useEffect(() => {
    if (!token || !clientId) return undefined
    let cancelled = false
    Promise.allSettled([
      api.listChannels(token, clientId),
      api.getInstagramConfig(token, clientId),
      api.getFacebookConfig(token, clientId),
    ]).then((results) => {
      if (cancelled) return
      const [channels, instagram, facebook] = results
      const ig = instagram.status === 'fulfilled' ? instagram.value : null
      const fb = facebook.status === 'fulfilled' ? facebook.value : null
      setLinks({
        youtube: channels.status === 'fulfilled' && (channels.value.channels || []).length > 0,
        instagram: Boolean(ig?.connection?.connected),
        facebook: Boolean(fb?.connection?.connected),
        instagramUsername: ig?.connection?.instagram_username || '',
        facebookUsername: fb?.connection?.facebook_username || '',
        facebookPage: fb?.connection?.selected_page_name || '',
      })
    })
    return () => {
      cancelled = true
    }
  }, [token, clientId, step])

  if (!loading && !token) return <Navigate to="/login" replace />
  if (!loading && user && user.setup_complete !== false) {
    return <Navigate to={clientWorkspacePath(user) || '/'} replace />
  }

  async function saveDetails(event) {
    event.preventDefault()
    if (!clientId) return
    setBusy(true)
    setError('')
    try {
      await api.updateClient(token, clientId, {
        name: name.trim(),
        plan,
        specialty: isCreatorPlan({ plan }) ? '' : specialty.trim(),
        niche: isCreatorPlan({ plan }) ? specialty.trim() : '',
        website_url: website.trim(),
        designation: designation.trim(),
      })
      await refreshUser()
      setStep(1)
    } catch (err) {
      setError(err.message || 'Could not save the details')
    } finally {
      setBusy(false)
    }
  }

  async function connect(kind) {
    setBusy(true)
    setError('')
    try {
      if (kind === 'youtube') {
        const data = await api.googleLogin(token, clientId)
        window.location.href = data.authorization_url
        return
      }
      const setupStep = kind === 'instagram' ? 2 : 3
      const data = kind === 'instagram'
        ? await api.createInstagramConnectUrl(token, clientId, { return_to: 'setup', setup_step: setupStep })
        : await api.createFacebookConnectUrl(token, clientId, { return_to: 'setup', setup_step: setupStep })
      window.location.href = data.authorization_url
    } catch (err) {
      setError(err.message || 'Could not start the connection')
      setBusy(false)
    }
  }

  async function finish() {
    setBusy(true)
    setError('')
    try {
      await api.finishSetup(token)
      const me = await refreshUser()
      const base = clientWorkspacePath(me) || ''
      const next = links.instagram
        ? `${base}/videos?setup=connected`
        : links.facebook
          ? `${base}/social/generate?setup=connected`
          : `${base}?setup=connected`
      navigate(next || '/', { replace: true })
    } catch (err) {
      setError(err.message || 'Could not finish setup')
      setBusy(false)
    }
  }

  const connectedOnStep =
    (step === 1 && links.youtube) ||
    (step === 2 && links.instagram) ||
    (step === 3 && links.facebook)

  return (
    <div className="login-page">
      <div className="login-body">
        <div className="logo">
          <PlugMark size={48} />
        </div>
        <h1 className="login-wordmark">Set up Plug</h1>
        <p className="subtitle">Add the practice, then connect the accounts you want to post from.</p>
        <ol className="setup-steps">
          {STEPS.map((label, index) => (
            <li key={label}>
              <button
                type="button"
                className={index === step ? 'is-on' : ''}
                onClick={() => setStep(index)}
              >
                {label}
              </button>
            </li>
          ))}
        </ol>
        <div className="card login-box setup-card">
          {step === 0 ? (
            <form onSubmit={saveDetails}>
              <div className="input-group">
                <label htmlFor="setup-name">Practice or channel name</label>
                <input id="setup-name" required value={name} onChange={(event) => setName(event.target.value)} />
              </div>
              <div className="input-group">
                <label htmlFor="setup-plan">Plan</label>
                <select id="setup-plan" value={plan} onChange={(event) => setPlan(event.target.value)}>
                  {PLANS.map((row) => (
                    <option key={row.key} value={row.key}>{row.label}</option>
                  ))}
                </select>
              </div>
              <div className="input-group">
                <label htmlFor="setup-specialty">{isCreatorPlan({ plan }) ? 'Niche' : 'Specialty'}</label>
                <input id="setup-specialty" value={specialty} onChange={(event) => setSpecialty(event.target.value)} />
              </div>
              <div className="input-group">
                <label htmlFor="setup-role">Designation</label>
                <input id="setup-role" value={designation} onChange={(event) => setDesignation(event.target.value)} />
              </div>
              <div className="input-group">
                <label htmlFor="setup-web">Website</label>
                <input id="setup-web" value={website} onChange={(event) => setWebsite(event.target.value)} />
              </div>
              {error ? <div className="error-msg">{error}</div> : null}
              <button type="submit" className="btn btn-primary btn-block" disabled={busy || !clientId}>
                {busy ? 'Saving…' : 'Save and continue'}
              </button>
            </form>
          ) : (
            <div className="setup-connect">
              <p>
                {step === 1 && (links.youtube ? 'YouTube is connected.' : 'Connect the YouTube channel you will post to.')}
                {step === 2 && (
                  links.instagram
                    ? `Instagram is connected${links.instagramUsername ? ` as @${links.instagramUsername}` : ''}.`
                    : 'Connect the Instagram Professional account you will post to and review.'
                )}
                {step === 3 && (
                  links.facebook
                    ? `Facebook is connected${links.facebookPage ? ` · ${links.facebookPage}` : links.facebookUsername ? ` as ${links.facebookUsername}` : ''}.`
                    : 'Connect the Facebook Page you will post to.'
                )}
              </p>
              {step === 2 ? (
                <ul className="setup-perms mut">
                  <li>Identify your Instagram account</li>
                  <li>Publish posts and reels you approve</li>
                  <li>Show performance insights in Plug</li>
                </ul>
              ) : null}
              {step === 3 ? (
                <ul className="setup-perms mut">
                  <li>List Pages you manage</li>
                  <li>Publish posts you approve</li>
                  <li>Read Page content needed to publish</li>
                </ul>
              ) : null}
              {error ? <div className="error-msg">{error}</div> : null}
              {!connectedOnStep ? (
                <button
                  type="button"
                  className="btn btn-primary btn-block"
                  disabled={busy || !clientId}
                  onClick={() => connect(step === 1 ? 'youtube' : step === 2 ? 'instagram' : 'facebook')}
                >
                  {busy ? 'Opening…' : step === 1 ? 'Connect YouTube' : step === 2 ? 'Connect Instagram' : 'Connect Facebook'}
                </button>
              ) : (
                <p className="setup-connected-note">Connected. Continue when you are ready.</p>
              )}
              <div className="setup-nav">
                <button type="button" className="btn btn-secondary" onClick={() => setStep((value) => value - 1)}>
                  Back
                </button>
                {step < 3 ? (
                  <button
                    type="button"
                    className={connectedOnStep ? 'btn btn-primary' : 'btn btn-secondary'}
                    onClick={() => setStep((value) => value + 1)}
                  >
                    {connectedOnStep ? 'Continue' : 'Skip for now'}
                  </button>
                ) : (
                  <button type="button" className="btn btn-primary" disabled={busy} onClick={finish}>
                    {busy ? 'Finishing…' : 'Finish and open workspace'}
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
