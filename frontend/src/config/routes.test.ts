import { describe, expect, it } from 'vitest'
import { getStartedPath, ROUTES } from './routes'

describe('public routes', () => {
  it('Get Started opens registration for visitors', () => {
    expect(getStartedPath()).toBe('/register')
  })
  it('Get Started opens the dashboard when already signed in', () => {
    expect(getStartedPath(true)).toBe('/dashboard')
  })
  it('sign-in lives at /login and the app at /dashboard', () => {
    expect(ROUTES.signIn).toBe('/login')
    expect(ROUTES.app).toBe('/dashboard')
  })
})
