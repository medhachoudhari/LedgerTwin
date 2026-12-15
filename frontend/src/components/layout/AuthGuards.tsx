import type { ReactNode } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { ROUTES } from '../../config/routes'

export function FullScreenLoader({ label = 'Loading LedgerTwin…' }: { label?: string }) {
  return (
    <div className="grid min-h-dvh place-items-center bg-paper" role="status" aria-live="polite">
      <div className="text-center">
        <div className="mx-auto mb-4 h-9 w-9 animate-spin rounded-full border-2 border-hairline border-t-sage" aria-hidden />
        <p className="text-mauve-ink">{label}</p>
      </div>
    </div>
  )
}

/** Protected area: signed-out visitors are sent to /login (and returned here afterwards). */
export function RequireAuth({ children }: { children?: ReactNode }) {
  const { status } = useAuth()
  const loc = useLocation()
  if (status === 'loading') return <FullScreenLoader />
  if (status === 'anonymous') return <Navigate to={ROUTES.signIn} replace state={{ from: loc.pathname + loc.search }} />
  return <>{children ?? <Outlet />}</>
}

/** Login / register: a signed-in user is sent straight to the dashboard. */
export function PublicOnly({ children }: { children: ReactNode }) {
  const { status } = useAuth()
  if (status === 'loading') return <FullScreenLoader />
  if (status === 'authenticated') return <Navigate to={ROUTES.app} replace />
  return <>{children}</>
}

export function RequireAdmin({ children }: { children: ReactNode }) {
  const { isAdmin } = useAuth()
  return isAdmin ? <>{children}</> : <Navigate to={ROUTES.app} replace />
}
