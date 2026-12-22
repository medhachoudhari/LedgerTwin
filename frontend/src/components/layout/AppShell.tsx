import { Suspense, useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  ChevronDown,
  ChevronRight,
  Cpu,
  FileStack,
  FileText,
  GitCompareArrows,
  Landmark,
  Layers,
  LayoutDashboard,
  LineChart,
  ListChecks,
  LogOut,
  Menu,
  ScrollText,
  Settings as SettingsIcon,
  ShieldCheck,
  Upload,
  Wallet,
  X,
  TrendingDown,
  type LucideIcon,
} from 'lucide-react'
import { useAuth } from '../../context/AuthContext'
import { useWorkspace } from '../../context/WorkspaceContext'
import { useToast } from '../../context/ToastContext'
import { useAsync } from '../../hooks/useAsync'
import { api } from '../../services/api'
import { ROUTES } from '../../config/routes'
import { formatDate } from '../../utils/format'
import { Brand } from '../common/Brand'
import { Badge } from '../common/ui'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  end?: boolean
}
export const NAV: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/contracts', label: 'Loan Contracts', icon: FileText },
  { to: '/import', label: 'Statement Import', icon: Upload },
  { to: '/shadow-ledger', label: 'Shadow Ledger', icon: Layers },
  { to: '/reconciliation', label: 'Reconciliation', icon: GitCompareArrows, end: true },
  { to: '/reconciliation/timeline', label: 'Balance Timeline', icon: LineChart },
  { to: '/discrepancies', label: 'Discrepancy Explorer', icon: ListChecks },
  { to: '/audit', label: 'Audit Reports', icon: ScrollText },
  { to: '/floating-rate', label: 'Floating-Rate Verification', icon: TrendingDown },
  { to: '/rules', label: 'Rule Workbench & Z3', icon: Cpu },
  { to: '/colending', label: 'Co-Lending Quad-Twin', icon: Landmark },
  { to: '/borrower', label: 'Borrower Mode', icon: Wallet },
]
const ALL_TITLES: Array<[string, string]> = [...NAV.map((n): [string, string] => [n.to, n.label]), [ROUTES.settings, 'Settings']]

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || '?'
}

function NavItemLink({ item, onNavigate }: { item: NavItem; onNavigate?: () => void }) {
  const Icon = item.icon
  return (
    <NavLink
      to={item.to}
      end={item.end}
      onClick={onNavigate}
      className={({ isActive }) =>
        `group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-[1.02rem] transition-colors ${
          isActive ? 'bg-soft font-bold text-ink' : 'text-mauve-ink hover:bg-soft/60 hover:text-ink'
        }`
      }
    >
      {({ isActive }) => (
        <>
          <span className={`absolute inset-y-2 left-0 w-[3px] rounded-r bg-rose transition-opacity ${isActive ? 'opacity-100' : 'opacity-0'}`} />
          <Icon className={`h-[1.15rem] w-[1.15rem] shrink-0 ${isActive ? 'text-sage' : 'text-mauve group-hover:text-mauve-ink'}`} aria-hidden />
          {item.label}
        </>
      )}
    </NavLink>
  )
}

function SideNav({ onNavigate }: { onNavigate?: () => void }) {
  const { user, logout } = useAuth()
  const nav = useNavigate()
  const toast = useToast()
  const signOut = async () => {
    onNavigate?.()
    await logout()
    toast.success('Signed out')
    nav(ROUTES.signIn, { replace: true })
  }
  return (
    <div className="flex h-full flex-col border-r border-hairline bg-wine-deep">
      <div className="px-5 pb-5 pt-6">
        <Brand to={ROUTES.app} tagline="Ledger audit" />
      </div>
      <nav aria-label="Primary" className="flex-1 overflow-y-auto px-3">
        <p className="eyebrow mb-2 px-3">Workspace</p>
        <ul className="space-y-0.5">
          {NAV.map((n) => (
            <li key={n.to}><NavItemLink item={n} onNavigate={onNavigate} /></li>
          ))}
        </ul>
        <p className="eyebrow mb-2 mt-7 px-3">Account</p>
        <ul className="space-y-0.5">
          <li><NavItemLink item={{ to: ROUTES.settings, label: 'Settings', icon: SettingsIcon }} onNavigate={onNavigate} /></li>
          <li>
            <button onClick={signOut} className="group flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-[1.02rem] text-mauve-ink transition-colors hover:bg-crit-bg hover:text-crit">
              <LogOut className="h-[1.15rem] w-[1.15rem] shrink-0" aria-hidden /> Logout
            </button>
          </li>
        </ul>
      </nav>
      {user && (
        <div className="m-3 flex items-center gap-3 rounded-xl border border-hairline bg-sheet p-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-rose/25 text-base font-bold text-ink" aria-hidden>{initials(user.full_name)}</span>
          <div className="min-w-0">
            <p className="truncate text-base font-bold text-ink">{user.full_name}</p>
            <p className="truncate text-sm capitalize text-mauve-ink">{user.role}</p>
          </div>
        </div>
      )}
    </div>
  )
}

function HealthDot() {
  const { data, error, loading, reload } = useAsync((s) => api.health({ signal: s }), [])
  const ok = data?.status === 'ok' && data.database_connected
  const label = loading ? 'Checking API…' : error ? 'API unreachable' : ok ? `API online · v${data!.version}` : 'API degraded'
  return (
    <button onClick={reload} title={`${label} — click to re-check`} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-mauve-ink hover:bg-soft">
      <span className={`h-2.5 w-2.5 rounded-full ${loading ? 'animate-pulse bg-mauve' : error ? 'bg-crit' : ok ? 'bg-ok' : 'bg-warn'}`} aria-hidden />
      <span className="hidden 2xl:inline">{label}</span>
      <span className="sr-only 2xl:hidden">{label}</span>
    </button>
  )
}

function WorkingSet() {
  const { contracts, activeContractId, setActiveContractId, runs, activeRunId, setActiveRunId } = useWorkspace()
  const sel = 'h-9 w-full rounded-lg border border-hairline bg-soft px-2.5 text-sm text-ink focus:border-sage focus:outline-none'
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label className="flex min-w-0 items-center gap-1.5 text-sm text-mauve-ink">
        <FileStack className="h-4 w-4 shrink-0" aria-hidden />
        <span className="sr-only xl:not-sr-only">Contract</span>
        <select value={activeContractId ?? ''} onChange={(e) => setActiveContractId(e.target.value || null)} disabled={contracts.length === 0} className={`${sel} max-w-[10rem] lg:max-w-[12rem] xl:max-w-[15rem]`} aria-label="Working contract">
          {contracts.length === 0 && <option value="">No contracts</option>}
          {contracts.map((c) => <option key={c.contract_id} value={c.contract_id}>{c.contract_id}</option>)}
        </select>
      </label>
      <label className="flex min-w-0 items-center gap-1.5 text-sm text-mauve-ink">
        <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden />
        <span className="sr-only xl:not-sr-only">Run</span>
        <select value={activeRunId ?? ''} onChange={(e) => setActiveRunId(e.target.value || null)} disabled={runs.length === 0} className={`${sel} max-w-[10rem] lg:max-w-[12rem] xl:max-w-[17rem]`} aria-label="Reconciliation run">
          {runs.length === 0 && <option value="">No runs yet</option>}
          {runs.map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id} · {formatDate(r.as_of_date)}{r.is_latest ? ' · latest' : ''}</option>)}
        </select>
      </label>
    </div>
  )
}

function UserMenu() {
  const { user, logout } = useAuth()
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const click = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false)
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', click)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('mousedown', click)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  if (!user) return null
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open} aria-label={`Account menu for ${user.full_name}`} className="flex items-center gap-2 rounded-full border border-hairline bg-soft py-1 pl-1 pr-2.5 hover:border-sage/60">
        <span className="grid h-8 w-8 place-items-center rounded-full bg-rose/30 text-sm font-bold text-ink" aria-hidden>{initials(user.full_name)}</span>
        <ChevronDown className="h-4 w-4 text-mauve-ink" aria-hidden />
      </button>
      {open && (
        <div role="menu" className="fade-in absolute right-0 top-full z-50 mt-2 w-64 rounded-xl border border-hairline bg-soft p-2 shadow-lift">
          <div className="border-b border-hairline px-3 pb-2.5 pt-1.5">
            <p className="truncate text-base font-bold text-ink">{user.full_name}</p>
            <p className="truncate text-sm text-mauve-ink">{user.email}</p>
            <Badge tone="rose" className="mt-1.5 capitalize">{user.role}</Badge>
          </div>
          <Link role="menuitem" to={ROUTES.settings} onClick={() => setOpen(false)} className="mt-1 flex items-center gap-2.5 rounded-lg px-3 py-2 text-base hover:bg-sheet"><SettingsIcon className="h-4 w-4" aria-hidden /> Settings</Link>
          <button role="menuitem" onClick={async () => { setOpen(false); await logout(); nav(ROUTES.signIn, { replace: true }) }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-base hover:bg-crit-bg hover:text-crit"><LogOut className="h-4 w-4" aria-hidden /> Logout</button>
        </div>
      )}
    </div>
  )
}

function Crumbs() {
  const { pathname } = useLocation()
  const hit = ALL_TITLES.filter(([to]) => pathname === to || pathname.startsWith(`${to}/`)).sort((a, b) => b[0].length - a[0].length)[0]
  if (!hit) return null
  const sub = pathname.startsWith('/contracts/') ? decodeURIComponent(pathname.split('/')[2] ?? '') : null
  return (
    <nav aria-label="Breadcrumb" className="hidden shrink-0 items-center gap-1.5 whitespace-nowrap text-sm text-mauve-ink lg:flex">
      <Link to={ROUTES.app} className="hover:text-ink">LedgerTwin</Link>
      <ChevronRight className="h-3.5 w-3.5" aria-hidden />
      <span className={sub ? '' : 'font-bold text-ink'} aria-current={sub ? undefined : 'page'}>{hit[1]}</span>
      {sub && (<><ChevronRight className="h-3.5 w-3.5" aria-hidden /><span className="mono-id font-bold text-ink">{sub}</span></>)}
    </nav>
  )
}

export function AppShell() {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  const { canWrite } = useAuth()
  useEffect(() => setOpen(false), [pathname])

  return (
    <div className="min-h-dvh bg-paper lg:grid lg:grid-cols-[17.5rem_minmax(0,1fr)]">
      <aside className="no-print sticky top-0 hidden h-dvh lg:block"><SideNav /></aside>

      {open && (
        <div className="fixed inset-0 z-[70] lg:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} aria-hidden />
          <div className="fade-in absolute inset-y-0 left-0 w-[17.5rem] max-w-[85vw] shadow-lift"><SideNav onNavigate={() => setOpen(false)} /></div>
        </div>
      )}

      <div className="min-w-0">
        <header className="no-print sticky top-0 z-30 border-b border-hairline bg-paper/90 backdrop-blur">
          <div className="flex items-center gap-3 px-4 py-2.5 sm:px-6">
            <button onClick={() => setOpen((o) => !o)} className="grid h-10 w-10 place-items-center rounded-lg border border-hairline text-ink lg:hidden" aria-label={open ? 'Close navigation' : 'Open navigation'} aria-expanded={open}>
              {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
            <Crumbs />
            <div className="ml-auto flex min-w-0 flex-nowrap items-center gap-2">
              <WorkingSet />
              <HealthDot />
              <UserMenu />
            </div>
          </div>
          {!canWrite && (
            <p className="border-t border-hairline bg-info-bg px-4 py-1.5 text-center text-sm text-info sm:px-6">
              Your role is read-only: you can view everything, but creating or changing data is disabled.
            </p>
          )}
        </header>
        <main id="main" className="mx-auto w-full max-w-[96rem] px-4 pb-16 pt-7 sm:px-6 lg:px-8">
          <Suspense fallback={<div className="skeleton h-40 w-full" role="status" aria-label="Loading page" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  )
}
