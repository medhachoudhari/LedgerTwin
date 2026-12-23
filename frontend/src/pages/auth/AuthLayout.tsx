import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { Brand } from '../../components/common/Brand'
import { ROUTES } from '../../config/routes'

/** Shared frame for sign-in, registration and password help. */
export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="lp min-h-dvh lg:grid lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <aside className="ledger-lines relative hidden border-r border-lp-rule bg-lp-band lg:flex lg:flex-col lg:justify-between lg:p-12">
        <Brand to={ROUTES.home} size="lg" />
        <div className="max-w-md">
          <p className="lp-kicker">Independent loan-ledger audit</p>
          <p className="mt-5 text-4xl font-bold leading-tight text-lp-fg">Every loan has two sides. Make sure they agree.</p>
          <p className="mt-6 text-lg leading-relaxed text-lp-muted">
            Rebuild what a loan should look like from its contract, compare it with the lender’s records, and explain every difference with evidence.
          </p>
          <div className="mt-10 flex items-center gap-3 text-sm text-lp-muted" aria-hidden>
            <span className="h-px flex-1 bg-lp-btn/60" />
            <span>expected</span>
            <span className="h-2 w-2 rounded-full bg-lp-btn" />
            <span>actual</span>
            <span className="h-px flex-1 bg-lp-accent/60" />
          </div>
        </div>
        <p className="text-sm text-lp-muted">An independent verification prototype for analytical review.</p>
      </aside>
      <main id="main" className="flex min-h-dvh flex-col px-5 py-8 sm:px-10">
        <div className="flex items-center justify-between lg:justify-end">
          <span className="lg:hidden"><Brand to={ROUTES.home} /></span>
          <Link to={ROUTES.home} className="inline-flex items-center gap-2 text-base text-lp-muted hover:text-lp-fg">
            <ArrowLeft className="h-4 w-4" aria-hidden /> Back to home
          </Link>
        </div>
        <div className="mx-auto my-auto w-full max-w-md py-10">
          <h1 className="text-4xl font-bold leading-tight text-lp-fg">{title}</h1>
          {subtitle && <p className="mt-3 text-lg leading-relaxed text-lp-muted">{subtitle}</p>}
          <div className="mt-8">{children}</div>
          {footer && <div className="mt-8 border-t border-lp-rule pt-6 text-center text-base text-lp-muted">{footer}</div>}
        </div>
      </main>
    </div>
  )
}

export function FormAlert({ children, tone = 'error' }: { children: ReactNode; tone?: 'error' | 'warning' | 'info' }) {
  const cls = tone === 'error' ? 'border-crit/40 bg-crit-bg text-crit' : tone === 'warning' ? 'border-warn/40 bg-warn-bg text-warn' : 'border-info/40 bg-info-bg text-info'
  return (
    <div role={tone === 'info' ? 'status' : 'alert'} className={`mb-5 rounded-md border px-4 py-3 text-base ${cls}`}>
      {children}
    </div>
  )
}
