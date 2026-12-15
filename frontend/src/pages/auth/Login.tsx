import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { Button, Input } from '../../components/common/ui'
import { useAuth } from '../../context/AuthContext'
import { ROUTES } from '../../config/routes'
import { ApiError, describeError } from '../../services/http'
import { AuthLayout, FormAlert } from './AuthLayout'
import { PasswordField } from './PasswordField'

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function Login() {
  const { login, config, sessionExpired, clearExpiredNotice } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()
  const from = (loc.state as { from?: string } | null)?.from
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(false)
  const [touched, setTouched] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<ApiError | Error | null>(null)

  const errs = {
    email: !email.trim() ? 'Enter your email address.' : !EMAIL_RE.test(email.trim()) ? 'Enter a valid email address, e.g. name@company.com.' : undefined,
    password: !password ? 'Enter your password.' : undefined,
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setTouched(true)
    setError(null)
    if (errs.email || errs.password) return
    setPending(true)
    try {
      await login(email.trim(), password, remember)
      clearExpiredNotice()
      nav(from && from.startsWith('/') && !from.startsWith('//') ? from : ROUTES.app, { replace: true })
    } catch (err) {
      setError(err as Error)
      setPending(false)
    }
  }

  const api = error instanceof ApiError ? error : null
  return (
    <AuthLayout
      title="Sign in"
      subtitle="Welcome back. Sign in to continue your reconciliation work."
      footer={
        config?.registration_enabled === false ? (
          'Registration is currently disabled. Ask an administrator for an account.'
        ) : (
          <>New to LedgerTwin? <Link to={ROUTES.signUp} className="font-bold text-lp-btn hover:underline">Create an account</Link></>
        )
      }
    >
      {sessionExpired && <FormAlert tone="warning">Your session ended. Please sign in again.</FormAlert>}
      {error && (
        <FormAlert>
          {api?.code === 'INVALID_CREDENTIALS' ? 'Invalid email or password.' : api?.isNetwork ? 'Cannot reach the LedgerTwin server. Check that the backend is running.' : describeError(error)}
        </FormAlert>
      )}
      <form onSubmit={submit} noValidate className="space-y-5">
        <Input label="Email address" type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} error={touched ? errs.email : undefined} placeholder="name@company.com" />
        <PasswordField label="Password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} error={touched ? errs.password : undefined} />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="flex cursor-pointer items-center gap-2.5 text-base text-lp-muted">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="h-4 w-4 accent-[#8FB9A5]" />
            Remember me for 30 days
          </label>
          <Link to={ROUTES.forgotPassword} className="text-base text-lp-accent hover:underline">Forgot password?</Link>
        </div>
        <Button type="submit" variant="primary" loading={pending} className="!h-12 w-full !text-lg">
          {pending ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
    </AuthLayout>
  )
}
