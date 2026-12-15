import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Check, Circle } from 'lucide-react'
import { Button, Input } from '../../components/common/ui'
import { useAuth } from '../../context/AuthContext'
import { ROUTES } from '../../config/routes'
import { ApiError, describeError } from '../../services/http'
import { AuthLayout, FormAlert } from './AuthLayout'
import { PasswordField } from './PasswordField'

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function Register() {
  const { register, config } = useAuth()
  const nav = useNavigate()
  const min = config?.min_password_length ?? 10
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [touched, setTouched] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const rules = useMemo(
    () => [
      { ok: password.length >= min, label: `At least ${min} characters` },
      { ok: /[A-Za-z]/.test(password) && /\d/.test(password), label: 'Letters and numbers' },
    ],
    [password, min],
  )
  const errs = {
    name: !name.trim() ? 'Enter your full name.' : undefined,
    email: !email.trim() ? 'Enter your email address.' : !EMAIL_RE.test(email.trim()) ? 'Enter a valid email address.' : undefined,
    password: rules.every((r) => r.ok) ? undefined : 'The password does not meet the requirements below.',
    confirm: confirm !== password ? 'The passwords do not match.' : undefined,
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setTouched(true)
    setError(null)
    if (Object.values(errs).some(Boolean)) return
    setPending(true)
    try {
      await register(name.trim(), email.trim(), password)
      nav(ROUTES.app, { replace: true })
    } catch (err) {
      setError(err as Error)
      setPending(false)
    }
  }

  if (config && !config.registration_enabled) {
    return (
      <AuthLayout title="Registration is closed" subtitle="New accounts can’t be created right now. Ask a LedgerTwin administrator to create one for you." footer={<Link to={ROUTES.signIn} className="font-bold text-lp-btn hover:underline">Back to sign in</Link>}>
        <p className="text-base text-lp-muted">If you already have an account, sign in instead.</p>
      </AuthLayout>
    )
  }
  const api = error instanceof ApiError ? error : null
  const problems = (api?.details as { problems?: string[] } | undefined)?.problems
  return (
    <AuthLayout
      title="Create your account"
      subtitle="Get started with independent loan-ledger reconciliation."
      footer={<>Already have an account? <Link to={ROUTES.signIn} className="font-bold text-lp-btn hover:underline">Sign in</Link></>}
    >
      {error && (
        <FormAlert>
          {api?.code === 'EMAIL_ALREADY_REGISTERED' ? 'An account with this email already exists. Try signing in.' : problems?.length ? problems.join(' ') : describeError(error)}
        </FormAlert>
      )}
      <form onSubmit={submit} noValidate className="space-y-5">
        <Input label="Full name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} error={touched ? errs.name : undefined} />
        <Input label="Work email" type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} error={touched ? errs.email : undefined} placeholder="name@company.com" />
        <div>
          <PasswordField label="Password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} error={touched ? errs.password : undefined} />
          <ul className="mt-2 space-y-1" aria-label="Password requirements">
            {rules.map((r) => (
              <li key={r.label} className={`flex items-center gap-2 text-sm ${r.ok ? 'text-ok' : 'text-lp-muted'}`}>
                {r.ok ? <Check className="h-4 w-4" aria-hidden /> : <Circle className="h-3.5 w-3.5" aria-hidden />}
                {r.label}
                <span className="sr-only">{r.ok ? ' — met' : ' — not yet met'}</span>
              </li>
            ))}
          </ul>
        </div>
        <PasswordField label="Confirm password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} error={touched ? errs.confirm : undefined} />
        <Button type="submit" variant="primary" loading={pending} className="!h-12 w-full !text-lg">
          {pending ? 'Creating account…' : 'Create account'}
        </Button>
        <p className="text-sm text-lp-muted">Your password is stored only as a salted hash and can never be read back.</p>
      </form>
    </AuthLayout>
  )
}
