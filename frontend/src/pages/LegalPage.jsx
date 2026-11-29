import { Link } from 'react-router-dom'
import PlugMark from '../plug/components/PlugMark'

export function LegalFrame({ title, children }) {
  return (
    <div className="login-page">
      <div className="login-body legal-body">
        <Link to="/login" className="legal-brand">
          <PlugMark size={40} />
          <span>Plug</span>
        </Link>
        <h1>{title}</h1>
        <article className="legal-copy">{children}</article>
        <p className="login-footer legal-links">
          <Link to="/privacy">Privacy</Link>
          <Link to="/terms">Terms</Link>
          <Link to="/data-deletion">Data deletion</Link>
          <Link to="/login">Sign in</Link>
        </p>
      </div>
    </div>
  )
}

export function PrivacyPage() {
  return (
    <LegalFrame title="Privacy policy">
      <p>Last updated 25 November 2026. Plug is a product of Ripplica.</p>
      <p>
        This policy explains what we collect when you create a Plug account, connect YouTube, Instagram,
        Facebook, or Google Business Profile, and use the workspace to plan, review, and post content.
      </p>
      <h2>Information we collect</h2>
      <ul>
        <li>Account details you give us: name, email, password, and practice or channel details.</li>
        <li>Content you add: scripts, voice recordings, videos, comments, titles, and descriptions.</li>
        <li>
          Connection data from the accounts you authorize, such as channel or page name, identifiers, and
          Meta access tokens needed to publish and read analytics.
        </li>
        <li>
          Performance metrics from connected Instagram and Facebook accounts when you grant insights or
          engagement permissions (for example reach, views, likes, and comments).
        </li>
        <li>Basic technical data such as sign-in time and the browser you use.</li>
      </ul>
      <h2>How we use it</h2>
      <p>
        We use this information to run your workspace, show production status, generate metadata you ask for,
        publish or schedule to the accounts you connect, and show performance. We do not sell personal information.
      </p>
      <h2>Meta connections</h2>
      <p>
        When you connect Instagram or Facebook, Plug stores tokens and account identifiers so we can publish
        content you approve and show analytics. You can disconnect those accounts anytime in Client Profile →
        Connections. You can also request deletion of account data on the{' '}
        <Link to="/data-deletion">data deletion</Link> page, or remove the Plug app from Meta settings
        (which triggers our deauthorize callback and clears stored Meta tokens).
      </p>
      <h2>Who can see it</h2>
      <p>
        People you invite to the project, and Ripplica staff who support that project, can see the workspace
        data needed to do the work. Connected platforms receive only what you choose to publish.
      </p>
      <h2>How long we keep it</h2>
      <p>
        We keep account and content data while the account is active. You can ask us to delete it. We may keep
        a short record of the deletion request itself.
      </p>
      <h2>Contact</h2>
      <p>
        Questions and deletion requests: <a href="mailto:privacy@ripplica.com">privacy@ripplica.com</a>.
        You can also use the <Link to="/data-deletion">data deletion</Link> page.
      </p>
    </LegalFrame>
  )
}

export function TermsPage() {
  return (
    <LegalFrame title="Terms of use">
      <p>Last updated 25 November 2026. These terms cover the Plug workspace operated by Ripplica.</p>
      <h2>The account</h2>
      <p>
        You need a verified email, or a Google account, to create a Plug account. You are responsible for
        the sign-in and for the people you allow into the project.
      </p>
      <h2>Connected accounts</h2>
      <p>
        Connect only YouTube channels, Instagram accounts, Facebook pages, and Google profiles that you are
        allowed to manage. Publishing uses the permissions you grant. You can disconnect them from the project.
      </p>
      <h2>Your content</h2>
      <p>
        Scripts, recordings, videos, and comments you add stay yours. You give Plug permission to store that
        material and to send it to a connected platform when you or your team publish it.
      </p>
      <h2>Acceptable use</h2>
      <p>
        Do not use Plug to break the law, to post content you do not have rights to, or to interfere with the
        service. We may suspend an account that does.
      </p>
      <h2>The service</h2>
      <p>
        Plug is provided as available. Features that depend on YouTube, Meta, or Google work only while those
        platforms allow the connection. These terms are governed by the laws that apply to Ripplica.
      </p>
      <p>
        Questions: <a href="mailto:privacy@ripplica.com">privacy@ripplica.com</a>.
      </p>
    </LegalFrame>
  )
}
