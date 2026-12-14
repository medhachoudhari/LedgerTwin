import { Suspense, useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { Menu, X, ChevronRight, ShieldCheck, FileStack } from 'lucide-react'
import { useWorkspace } from '../../context/WorkspaceContext'
import { useAsync } from '../../hooks/useAsync'
import { api } from '../../services/api'
import { formatDate } from '../../utils/format'
import { StatusBadge } from '../common/badges'

export const NAV = [
  { to: '/', label: 'Dashboard', folio: '01', end: true },
  { to: '/contracts', label: 'Loan Contracts', folio: '02' },
  { to: '/import', label: 'Statement Import', folio: '03' },
  { to: '/shadow-ledger', label: 'Shadow Ledger', folio: '04' },
  { to: '/reconciliation', label: 'Reconciliation', folio: '05', child: { to: '/reconciliation/timeline', label: 'Balance Timeline' } },
  { to: '/discrepancies', label: 'Discrepancy Explorer', folio: '06' },
  { to: '/audit', label: 'Audit Reports', folio: '07' },
] as const

function Brand() {
  return (
    <Link to="/" className="flex items-center gap-3" aria-label="LedgerTwin home">
      <svg viewBox="0 0 32 32" className="h-8 w-8" aria-hidden>
        <rect width="32" height="32" rx="7" fill="#32292F" />
        <path d="M11 7v18M21 7v18" stroke="#A98296" strokeWidth="2.4" strokeLinecap="round" />
        <path d="M7 12h8M17 20h8" stroke="#E9DFE3" strokeWidth="2.4" strokeLinecap="round" />
      </svg>
      <div className="leading-none">
        <span className="font-display text-[1.35rem] tracking-tight text-paper">LedgerTwin</span>
        <span className="mt-1 block text-[0.6rem] font-medium uppercase tracking-[0.2em] text-rose">Independent ledger audit</span>
      </div>
    </Link>
  )
}

function SideNav({ onNavigate }: { onNavigate?: () => void }) {
  const { activeContract } = useWorkspace()
  return (
    <div className="flex h-full flex-col bg-wine-deep text-paper">
      <div className="px-5 pb-6 pt-6">
        <Brand />
      </div>
      <nav aria-label="Primary" className="flex-1 overflow-y-auto px-3">
        <p className="eyebrow mb-2 px-2 !text-rose/80">Ledger book</p>
        <ul className="space-y-0.5">
          {NAV.map((n) => (
            <li key={n.to}>
              <NavLink
                to={n.to}
                end={'end' in n ? n.end : false}
                onClick={onNavigate}
                className={({ isActive }) =>
                  `group relative flex items-center gap-3 rounded-md px-2 py-2.5 text-sm transition-colors ${
                    isActive ? 'bg-wine text-white' : 'text-soft/80 hover:bg-wine/60 hover:text-white'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <span className={`absolute inset-y-1.5 left-0 w-0.5 rounded bg-rose transition-opacity ${isActive ? 'opacity-100' : 'opacity-0'}`} />
                    <span className={`font-mono text-[0.68rem] ${isActive ? 'text-rose' : 'text-mauve'}`}>{n.folio}</span>
                    <span className="font-medium">{n.label}</span>
                  </>
                )}
              </NavLink>
              {'child' in n && n.child && (
                <NavLink
                  to={n.child.to}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    `ml-9 mt-0.5 flex items-center gap-2 rounded-md px-2 py-1.5 text-[0.82rem] transition-colors ${
                      isActive ? 'text-white' : 'text-soft/60 hover:text-white'
                    }`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <span className={`h-px w-3 ${isActive ? 'bg-rose' : 'bg-mauve'}`} />
                      {n.child.label}
                    </>
                  )}
                </NavLink>
              )}
            </li>
          ))}
        </ul>
      </nav>
      <div className="m-3 rounded-md border border-wine-lift bg-wine/50 p-3">
        <p className="eyebrow !text-rose/80">Working contract</p>
        {activeContract ? (
          <>
            <p className="mono-id mt-1 break-all text-paper">{activeContract.contract_id}</p>
            <p className="mt-0.5 text-xs text-soft/60">Disbursed {formatDate(activeContract.disbursement_date)}</p>
          </>
        ) : (
          <p className="mt-1 text-xs text-soft/60">None selected</p>
        )}
      </div>
      <p className="px-5 pb-4 text-[0.68rem] leading-snug text-mauve">
        Analytical variances for human review — not a fraud finding or audit opinion.
      </p>
    </div>
  )
}

function HealthDot() {
  const { data, error, loading, reload } = useAsync((s) => api.health({ signal: s }), [])
  const ok = data?.status === 'ok' && data.database_connected
  const label = loading ? 'Checking API…' : error ? 'API unreachable' : ok ? `API online · v${data!.version}` : 'API degraded'
  return (
    <button
      onClick={reload}
      title={`${label} — click to re-check`}
      className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs text-mauve-ink hover:bg-soft"
    >
      <span
        className={`h-2 w-2 rounded-full ${loading ? 'bg-mauve animate-pulse' : error ? 'bg-crit' : ok ? 'bg-ok' : 'bg-warn'}`}
        aria-hidden
      />
      <span className="hidden 2xl:inline">{label}</span>
      <span className="sr-only 2xl:hidden">{label}</span>
    </button>
  )
}

function WorkingSet() {
  const { contracts, activeContractId, setActiveContractId, runs, activeRunId, setActiveRunId } = useWorkspace()
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label className="flex items-center gap-1.5 text-xs text-mauve-ink">
        <FileStack className="h-3.5 w-3.5" aria-hidden />
        <span className="sr-only sm:not-sr-only">Contract</span>
        <select
          value={activeContractId ?? ''}
          onChange={(e) => setActiveContractId(e.target.value || null)}
          disabled={contracts.length === 0}
          className="h-8 w-full max-w-[11rem] rounded-md border border-hairline bg-white px-2 text-xs text-ink focus:border-rose-deep focus:outline-none lg:max-w-[13rem] xl:max-w-[16rem]"
          aria-label="Working contract"
        >
          {contracts.length === 0 && <option value="">No contracts</option>}
          {contracts.map((c) => (
            <option key={c.contract_id} value={c.contract_id}>
              {c.contract_id}
            </option>
          ))}
        </select>
      </label>
      <label className="flex items-center gap-1.5 text-xs text-mauve-ink">
        <ShieldCheck className="h-3.5 w-3.5" aria-hidden />
        <span className="sr-only sm:not-sr-only">Run</span>
        <select
          value={activeRunId ?? ''}
          onChange={(e) => setActiveRunId(e.target.value || null)}
          disabled={runs.length === 0}
          className="h-8 w-full max-w-[11rem] rounded-md border border-hairline bg-white px-2 text-xs text-ink focus:border-rose-deep focus:outline-none lg:max-w-[13rem] xl:max-w-[17rem]"
          aria-label="Reconciliation run"
        >
          {runs.length === 0 && <option value="">No runs yet</option>}
          {runs.map((r) => (
            <option key={r.run_id} value={r.run_id}>
              {r.run_id} · as of {formatDate(r.as_of_date)}
              {r.is_latest ? ' · latest' : ''}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}

function Crumbs() {
  const { pathname } = useLocation()
  const parts = NAV.find((n) => (n.to === '/' ? pathname === '/' : pathname.startsWith(n.to)))
  if (!parts) return null
  const child = 'child' in parts && parts.child && pathname.startsWith(parts.child.to)
  const sub = pathname.startsWith('/contracts/') ? decodeURIComponent(pathname.split('/')[2] ?? '') : null
  return (
    <nav aria-label="Breadcrumb" className="hidden shrink-0 items-center gap-1 whitespace-nowrap text-xs text-mauve-ink lg:flex">
      <span>LedgerTwin</span>
      <ChevronRight className="h-3 w-3" aria-hidden />
      <span className={child || sub ? '' : 'font-medium text-wine'}>{parts.label}</span>
      {child && 'child' in parts && parts.child && (
        <>
          <ChevronRight className="h-3 w-3" aria-hidden />
          <span className="font-medium text-wine">{parts.child.label}</span>
        </>
      )}
      {sub && (
        <>
          <ChevronRight className="h-3 w-3" aria-hidden />
          <span className="mono-id font-medium text-wine">{sub}</span>
        </>
      )}
    </nav>
  )
}

export function AppShell() {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  const { activeRun } = useWorkspace()
  useEffect(() => setOpen(false), [pathname])

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[17rem_minmax(0,1fr)]">
      <aside className="no-print sticky top-0 hidden h-dvh lg:block">
        <SideNav />
      </aside>

      {open && (
        <div className="fixed inset-0 z-[70] lg:hidden">
          <div className="absolute inset-0 bg-wine-deep/60" onClick={() => setOpen(false)} aria-hidden />
          <div className="fade-in absolute inset-y-0 left-0 w-[17rem] max-w-[85vw] shadow-lift">
            <SideNav onNavigate={() => setOpen(false)} />
          </div>
        </div>
      )}

      <div className="min-w-0">
        <header className="no-print sticky top-0 z-30 border-b border-hairline bg-paper/90 backdrop-blur">
          <div className="flex items-center gap-3 px-4 py-2.5 sm:px-6">
            <button
              onClick={() => setOpen((o) => !o)}
              className="grid h-9 w-9 place-items-center rounded-md border border-hairline text-wine lg:hidden"
              aria-label={open ? 'Close navigation' : 'Open navigation'}
              aria-expanded={open}
            >
              {open ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
            <Crumbs />
            <div className="ml-auto flex min-w-0 flex-nowrap items-center gap-2">
              <WorkingSet />
              {activeRun && <span className="hidden 2xl:block"><StatusBadge status={activeRun.status} /></span>}
              <HealthDot />
            </div>
          </div>
        </header>
        <main id="main" className="mx-auto w-full max-w-[96rem] px-4 pb-16 pt-6 sm:px-6 lg:px-8">
          <Suspense fallback={<div className="skeleton h-40 w-full" role="status" aria-label="Loading page" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  )
}
