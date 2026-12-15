import { Link } from 'react-router-dom'
import { ROUTES } from '../../config/routes'
import { AuthLayout, FormAlert } from './AuthLayout'

/**
 * Honest placeholder: email-based reset needs an outbound mail service that LedgerTwin does not have configured.
 * The working recovery path is an administrator-set password (Settings → Users).
 */
export default function ForgotPassword() {
  return (
    <AuthLayout title="Forgot your password?" subtitle="Self-service reset by email isn’t available on this installation." footer={<Link to={ROUTES.signIn} className="font-bold text-lp-btn hover:underline">Back to sign in</Link>}>
      <FormAlert tone="info">No email delivery service is configured for LedgerTwin, so reset links can’t be sent.</FormAlert>
      <ol className="space-y-5 text-lg leading-relaxed text-lp-muted">
        <li>
          <span className="font-bold text-lp-fg">Ask an administrator.</span> A LedgerTwin administrator can set a new password for you in <em>Settings → Users</em>. All your existing sessions are ended and any lockout is cleared.
        </li>
        <li>
          <span className="font-bold text-lp-fg">Remember it after all?</span> <Link to={ROUTES.signIn} className="text-lp-btn underline">Sign in</Link>. After too many wrong attempts an account locks for a few minutes.
        </li>
      </ol>
      <p className="mt-8 text-sm text-lp-muted">Operators: connecting an email service for automatic reset links is a documented future step (see docs/AUTHENTICATION.md).</p>
    </AuthLayout>
  )
}
