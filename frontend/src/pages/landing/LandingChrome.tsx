import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Menu, X } from 'lucide-react'
import { Brand } from '../../components/common/Brand'
import { useAuth } from '../../context/AuthContext'
import { getStartedPath, ROUTES } from '../../config/routes'

export const SECTIONS = [
  { id: 'product', label: 'Product' },
  { id: 'how-it-works', label: 'How It Works' },
  { id: 'capabilities', label: 'Capabilities' },
  { id: 'about', label: 'About' },
] as const

/** In-page navigation: smooth scroll (instant under reduced-motion), update the hash, move focus. */
export function jumpTo(id: string) {
  const el = document.getElementById(id)
  if (!el) return
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  history.replaceState(null, '', `#${id}`)
  el.focus({ preventScroll: true })
}

export function SectionLink({ id, children, className = '', onClick }: { id: string; children: React.ReactNode; className?: string; onClick?: () => void }) {
  return (
    <a href={`#${id}`} className={className} onClick={(e) => { e.preventDefault(); jumpTo(id); onClick?.() }}>
      {children}
    </a>
  )
}

const BTN = 'inline-flex items-center justify-center rounded-lg font-bold transition-[filter,background-color] '
export function PrimaryButton({ to, children, size = 'md' }: { to: string; children: React.ReactNode; size?: 'md' | 'lg' }) {
  return <Link to={to} className={`${BTN} bg-lp-btn text-lp-btn-fg hover:brightness-110 ${size === 'lg' ? 'h-14 px-8 text-xl' : 'h-11 px-5 text-lg'}`}>{children}</Link>
}
export function SecondaryLink({ to, children, size = 'md' }: { to: string; children: React.ReactNode; size?: 'md' | 'lg' }) {
  return <Link to={to} className={`${BTN} border border-lp-rule bg-lp-surface/60 text-lp-fg hover:border-lp-btn/70 hover:bg-lp-surface ${size === 'lg' ? 'h-14 px-8 text-xl' : 'h-11 px-5 text-lg'}`}>{children}</Link>
}

export function LandingNav() {
  const [open, setOpen] = useState(false)
  const { status } = useAuth()
  const signedIn = status === 'authenticated'
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [open])

  return (
    <header className="sticky top-0 z-40 border-b border-lp-rule bg-lp-bg/85 backdrop-blur">
      <div className="mx-auto flex h-[4.75rem] max-w-[88rem] items-center gap-6 px-5 sm:px-8">
        <Brand to={ROUTES.home} />
        <nav aria-label="Product" className="ml-8 hidden items-center gap-1 lg:flex">
          {SECTIONS.map((s) => (
            <SectionLink key={s.id} id={s.id} className="rounded-md px-3.5 py-2 text-lg text-lp-muted transition-colors hover:text-lp-fg">{s.label}</SectionLink>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          {signedIn ? (
            <PrimaryButton to={ROUTES.app}>Open dashboard</PrimaryButton>
          ) : (
            <>
              <Link to={ROUTES.signIn} className="hidden rounded-md px-3.5 py-2 text-lg font-bold text-lp-fg hover:bg-lp-surface sm:block">Sign In</Link>
              <span className="hidden sm:block"><PrimaryButton to={getStartedPath()}>Get Started</PrimaryButton></span>
            </>
          )}
          <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls="landing-menu" aria-label={open ? 'Close menu' : 'Open menu'} className="grid h-11 w-11 place-items-center rounded-lg border border-lp-rule text-lp-fg lg:hidden">
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>
      {open && (
        <div id="landing-menu" className="border-t border-lp-rule bg-lp-bg px-5 pb-6 pt-3 lg:hidden">
          <nav aria-label="Product (mobile)" className="flex flex-col">
            {SECTIONS.map((s) => (
              <SectionLink key={s.id} id={s.id} onClick={() => setOpen(false)} className="border-b border-lp-rule py-4 text-2xl">{s.label}</SectionLink>
            ))}
          </nav>
          {!signedIn && (
            <div className="mt-5 flex flex-wrap gap-3">
              <SecondaryLink to={ROUTES.signIn}>Sign In</SecondaryLink>
              <PrimaryButton to={getStartedPath()}>Get Started</PrimaryButton>
            </div>
          )}
        </div>
      )}
    </header>
  )
}

export function LandingFooter() {
  const { status } = useAuth()
  const signedIn = status === 'authenticated'
  return (
    <footer className="border-t border-lp-rule bg-lp-bg">
      <div className="mx-auto grid max-w-[88rem] gap-12 px-5 py-16 sm:px-8 md:grid-cols-[1.4fr_1fr_1fr]">
        <div className="max-w-md">
          <Brand to={ROUTES.home} />
          <p className="mt-5 text-lg leading-relaxed text-lp-muted">An independent loan-ledger reconstruction and explainable reconciliation system. It rebuilds what a loan should look like from its contract, compares it with the lender’s records and documents every difference with evidence.</p>
        </div>
        <nav aria-label="Footer product">
          <p className="lp-kicker mb-4">Product</p>
          <ul className="space-y-3 text-lg">
            {SECTIONS.map((s) => <li key={s.id}><SectionLink id={s.id} className="text-lp-muted hover:text-lp-fg">{s.label}</SectionLink></li>)}
          </ul>
        </nav>
        <nav aria-label="Footer account">
          <p className="lp-kicker mb-4">Account</p>
          <ul className="space-y-3 text-lg">
            {signedIn ? (
              <li><Link to={ROUTES.app} className="text-lp-muted hover:text-lp-fg">Open dashboard</Link></li>
            ) : (
              <>
                <li><Link to={ROUTES.signIn} className="text-lp-muted hover:text-lp-fg">Sign In</Link></li>
                <li><Link to={getStartedPath()} className="text-lp-muted hover:text-lp-fg">Get Started</Link></li>
              </>
            )}
          </ul>
        </nav>
      </div>
      <div className="border-t border-lp-rule">
        <p className="mx-auto max-w-[88rem] px-5 py-6 text-base text-lp-muted sm:px-8">
          © {new Date().getFullYear()} LedgerTwin. An independent verification prototype — not a loan management system, a fraud detector, a statutory audit opinion or a compliance certification.
        </p>
      </div>
    </footer>
  )
}
