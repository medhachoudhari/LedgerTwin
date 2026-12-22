/**
 * Route configuration. Authentication is real (see docs/AUTHENTICATION.md): "Get Started" opens registration,
 * which signs the new user in and lands on the dashboard.
 */
export const ROUTES = {
  home: '/',
  app: '/dashboard',
  borrower: '/borrower',
  rules: '/rules',
  colending: '/colending',
  signIn: '/login',
  signUp: '/register',
  forgotPassword: '/forgot-password',
  settings: '/settings',
} as const

export const getStartedPath = (signedIn = false): string => (signedIn ? ROUTES.app : ROUTES.signUp)
