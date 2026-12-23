import { useState } from 'react'
import { KeyRound, ShieldCheck, Users as UsersIcon } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Badge, Button, ErrorState, KeyValue, Panel, SkeletonRows } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { Modal, useConfirm } from '../components/common/Overlays'
import { PasswordField } from './auth/PasswordField'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useAsync } from '../hooks/useAsync'
import { authApi } from '../services/api'
import { ApiError, describeError } from '../services/http'
import { formatDateTime } from '../utils/format'
import type { Role, User } from '../types/api'

const ROLE_HELP: Record<Role, string> = {
  viewer: 'Read-only. Can view contracts, ledgers, reconciliations, discrepancies and reports.',
  analyst: 'Everything a viewer can do, plus creating contracts, importing statements, generating Shadow Ledgers, running reconciliations and recording reviewer decisions.',
  admin: 'Everything an analyst can do, plus managing users and roles.',
}

function ChangePassword() {
  const toast = useToast()
  const { config } = useAuth()
  const min = config?.min_password_length ?? 10
  const [cur, setCur] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [touched, setTouched] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<ApiError | Error | null>(null)
  const [done, setDone] = useState(false)
  const errs = {
    cur: !cur ? 'Enter your current password.' : undefined,
    next: next.length < min ? `Use at least ${min} characters.` : !/[A-Za-z]/.test(next) || !/\d/.test(next) ? 'Include letters and numbers.' : undefined,
    again: again !== next ? 'The passwords do not match.' : undefined,
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setTouched(true)
    setError(null)
    setDone(false)
    if (errs.cur || errs.next || errs.again) return
    setPending(true)
    try {
      await authApi.changePassword({ current_password: cur, new_password: next })
      setCur('')
      setNext('')
      setAgain('')
      setTouched(false)
      setDone(true)
      toast.success('Password changed', 'Your other devices have been signed out.')
    } catch (err) {
      setError(err as Error)
    } finally {
      setPending(false)
    }
  }
  const api = error instanceof ApiError ? error : null
  const problems = (api?.details as { problems?: string[] } | undefined)?.problems
  return (
    <Panel eyebrow="Security" title="Change password" actions={<KeyRound className="h-5 w-5 text-mauve" aria-hidden />}>
      <form onSubmit={submit} noValidate className="grid max-w-xl gap-4">
        {error && <div role="alert" className="rounded-md border border-crit/40 bg-crit-bg px-4 py-2.5 text-base text-crit">{problems?.join(' ') ?? describeError(error)}</div>}
        {done && <div role="status" className="rounded-md border border-ok/40 bg-ok-bg px-4 py-2.5 text-base text-ok">Password updated.</div>}
        <PasswordField label="Current password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} error={touched ? errs.cur : undefined} />
        <PasswordField label="New password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} error={touched ? errs.next : undefined} hint={`At least ${min} characters, with letters and numbers.`} />
        <PasswordField label="Confirm new password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} error={touched ? errs.again : undefined} />
        <div><Button type="submit" variant="primary" loading={pending}>Update password</Button></div>
      </form>
    </Panel>
  )
}

function UserAdmin() {
  const { user: me } = useAuth()
  const toast = useToast()
  const confirm = useConfirm()
  const list = useAsync((s) => authApi.listUsers({ signal: s }), [])
  const [resetFor, setResetFor] = useState<User | null>(null)
  const [pw, setPw] = useState('')
  const [pwErr, setPwErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const patch = async (u: User, body: { role?: Role; is_active?: boolean }, verb: string) => {
    try {
      await authApi.updateUser(u.id, body)
      toast.success(verb, u.email)
      list.reload()
    } catch (e) {
      toast.error('Could not update user', describeError(e))
    }
  }
  const changeRole = async (u: User, role: Role) => {
    if (role === u.role) return
    const ok = await confirm({ title: `Change role to ${role}?`, body: <>{u.full_name} will be able to: <em>{ROLE_HELP[role]}</em></>, confirmLabel: 'Change role' })
    if (ok) await patch(u, { role }, 'Role updated')
    else list.reload()
  }
  const toggle = async (u: User) => {
    const ok = await confirm({
      title: u.is_active ? 'Disable this account?' : 'Re-enable this account?',
      body: u.is_active ? `${u.email} will be signed out everywhere and will not be able to sign in.` : `${u.email} will be able to sign in again.`,
      confirmLabel: u.is_active ? 'Disable' : 'Enable',
      tone: u.is_active ? 'danger' : 'primary',
    })
    if (ok) await patch(u, { is_active: !u.is_active }, u.is_active ? 'Account disabled' : 'Account enabled')
  }
  const doReset = async () => {
    if (!resetFor) return
    setBusy(true)
    setPwErr(null)
    try {
      await authApi.resetUserPassword(resetFor.id, pw)
      toast.success('Password reset', `${resetFor.email} was signed out everywhere.`)
      setResetFor(null)
      setPw('')
    } catch (e) {
      setPwErr(e instanceof ApiError && (e.details as { problems?: string[] } | undefined)?.problems ? ((e.details as { problems: string[] }).problems.join(' ')) : describeError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel eyebrow="Administration" title="Users" actions={<UsersIcon className="h-5 w-5 text-mauve" aria-hidden />}>
      {list.loading ? <SkeletonRows rows={3} /> : list.error != null ? <ErrorState error={list.error} onRetry={list.reload} compact /> : (
        <DataTable
          caption="Users"
          rows={list.data?.users ?? []}
          rowKey={(u) => String(u.id)}
          columns={[
            { key: 'n', header: 'User', render: (u) => <div><p className="font-bold text-ink">{u.full_name}{u.id === me?.id && <span className="ml-2 text-xs font-normal text-mauve-ink">(you)</span>}</p><p className="text-sm text-mauve-ink">{u.email}</p></div> },
            { key: 'r', header: 'Role', render: (u) => (
              <select aria-label={`Role for ${u.email}`} value={u.role} onChange={(e) => changeRole(u, e.target.value as Role)} className="h-9 rounded-lg border border-hairline bg-soft px-2 text-base capitalize">
                {(['viewer', 'analyst', 'admin'] as const).map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            ) },
            { key: 's', header: 'Status', render: (u) => <Badge tone={u.is_active ? 'ok' : 'crit'} dot>{u.is_active ? 'Active' : 'Disabled'}</Badge> },
            { key: 'l', header: 'Last sign-in', hideBelow: 'md', render: (u) => <span className="text-sm text-mauve-ink">{u.last_login_at ? formatDateTime(u.last_login_at) : 'Never'}</span> },
            { key: 'a', header: '', align: 'right', render: (u) => (
              <div className="flex justify-end gap-2">
                <Button size="sm" onClick={() => { setResetFor(u); setPw(''); setPwErr(null) }}>Reset password</Button>
                <Button size="sm" variant={u.is_active ? 'ghost' : 'secondary'} onClick={() => toggle(u)}>{u.is_active ? 'Disable' : 'Enable'}</Button>
              </div>
            ) },
          ]}
        />
      )}
      <Modal open={!!resetFor} onClose={() => setResetFor(null)} title="Set a new password" footer={<><Button variant="ghost" onClick={() => setResetFor(null)}>Cancel</Button><Button variant="primary" loading={busy} onClick={doReset}>Set password</Button></>}>
        <p className="mb-4 text-base text-mauve-ink">Choose a temporary password for <span className="font-bold text-ink">{resetFor?.email}</span> and share it securely. Their sessions end and any lockout is cleared.</p>
        {pwErr && <p role="alert" className="mb-3 text-base text-crit">{pwErr}</p>}
        <PasswordField label="New password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
      </Modal>
    </Panel>
  )
}

export default function Settings() {
  const { user, isAdmin, config } = useAuth()
  if (!user) return null
  return (
    <>
      <PageHeader folio="" title="Settings" lede="Your account, security and — for administrators — who can access LedgerTwin." />
      <div className="space-y-6">
        <Panel eyebrow="Account" title="Profile" actions={<ShieldCheck className="h-5 w-5 text-mauve" aria-hidden />}>
          <KeyValue cols={3} items={[
            { k: 'Name', v: user.full_name },
            { k: 'Email', v: user.email },
            { k: 'Role', v: <span className="capitalize">{user.role}</span> },
            { k: 'Member since', v: formatDateTime(user.created_at) },
            { k: 'Last sign-in', v: user.last_login_at ? formatDateTime(user.last_login_at) : '—' },
            { k: 'Self-registration', v: config?.registration_enabled ? 'Enabled' : 'Disabled' },
          ]} />
          <p className="mt-5 rounded-md bg-soft px-4 py-3 text-base text-mauve-ink"><span className="font-bold text-ink">What your role allows.</span> {ROLE_HELP[user.role]}</p>
        </Panel>
        <ChangePassword />
        {isAdmin && <UserAdmin />}
        <Panel eyebrow="Notes" title="Account recovery">
          <p className="text-base leading-relaxed text-mauve-ink">Email-based password reset and email verification require an outgoing email service, which isn’t configured for this installation. Until one is connected, an administrator can set a new password for a user from the Users table above.</p>
        </Panel>
      </div>
    </>
  )
}
