import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { authApi } from '../services/api'
import { isAbortError, setUnauthorizedHandler } from '../services/http'
import type { AuthConfig, Role, User } from '../types/api'

type Status = 'loading' | 'authenticated' | 'anonymous'

interface AuthApi {
  status: Status
  user: User | null
  config: AuthConfig | null
  /** True for analyst/admin: the roles the backend allows to create or change data. */
  canWrite: boolean
  isAdmin: boolean
  /** Set when a signed-in session was rejected by the server (expired, revoked or account disabled). */
  sessionExpired: boolean
  login: (email: string, password: string, rememberMe: boolean) => Promise<User>
  register: (fullName: string, email: string, password: string) => Promise<User>
  logout: () => Promise<void>
  refreshUser: () => Promise<void>
  clearExpiredNotice: () => void
}

const Ctx = createContext<AuthApi | null>(null)
const WRITE: Role[] = ['analyst', 'admin']

/**
 * Real authentication state, resolved from the server on every page load via the HttpOnly session cookie.
 * Nothing about the session (no token, no password) is ever stored in JavaScript-readable storage.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading')
  const [user, setUser] = useState<User | null>(null)
  const [config, setConfig] = useState<AuthConfig | null>(null)
  const [sessionExpired, setSessionExpired] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    authApi.config({ signal: ctrl.signal }).then(setConfig).catch(() => undefined)
    authApi
      .me({ signal: ctrl.signal })
      .then((u) => {
        setUser(u)
        setStatus('authenticated')
      })
      .catch((e) => {
        if (isAbortError(e)) return
        setUser(null)
        setStatus('anonymous')
      })
    return () => ctrl.abort()
  }, [])

  // A protected API call came back 401: the session is gone.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser((prev) => {
        if (prev) setSessionExpired(true)
        return null
      })
      setStatus('anonymous')
    })
    return () => setUnauthorizedHandler(null)
  }, [])

  const login = useCallback(async (email: string, password: string, rememberMe: boolean) => {
    const u = await authApi.login({ email, password, remember_me: rememberMe })
    setUser(u)
    setStatus('authenticated')
    setSessionExpired(false)
    return u
  }, [])
  const register = useCallback(async (fullName: string, email: string, password: string) => {
    const u = await authApi.register({ full_name: fullName, email, password })
    setUser(u)
    setStatus('authenticated')
    return u
  }, [])
  const logout = useCallback(async () => {
    try {
      await authApi.logout()
    } finally {
      setUser(null)
      setStatus('anonymous')
      setSessionExpired(false)
    }
  }, [])
  const refreshUser = useCallback(async () => {
    setUser(await authApi.me())
  }, [])

  const value = useMemo<AuthApi>(
    () => ({
      status,
      user,
      config,
      canWrite: !!user && WRITE.includes(user.role),
      isAdmin: user?.role === 'admin',
      sessionExpired,
      login,
      register,
      logout,
      refreshUser,
      clearExpiredNotice: () => setSessionExpired(false),
    }),
    [status, user, config, sessionExpired, login, register, logout, refreshUser],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthApi {
  const c = useContext(Ctx)
  if (!c) throw new Error('useAuth outside AuthProvider')
  return c
}
