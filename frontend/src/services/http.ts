import type { FieldIssue } from '../types/api'

/** Empty string => same-origin (Vite proxy). Absolute URL => direct (needs backend CORS). */
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')
export const API_PREFIX = '/api/v1'

type UnauthorizedHandler = () => void
let onUnauthorized: UnauthorizedHandler | null = null
/** The auth context registers a callback so an expired/revoked session returns the user to sign-in. */
export function setUnauthorizedHandler(h: UnauthorizedHandler | null) {
  onUnauthorized = h
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown
  readonly issues: FieldIssue[]

  constructor(status: number, code: string, message: string, details?: unknown, issues: FieldIssue[] = []) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.issues = issues
  }

  get isNotFound() {
    return this.status === 404
  }
  get isNetwork() {
    return this.status === 0
  }
}

export function isAbortError(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

/** Parses both LedgerTwin domain errors and FastAPI 422 validation errors. */
async function toApiError(res: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    /* non-JSON body */
  }
  const b = body as Record<string, unknown> | null
  if (b && typeof b.error_code === 'string') {
    return new ApiError(res.status, b.error_code, String(b.message ?? res.statusText), b.details)
  }
  if (b && Array.isArray(b.detail)) {
    const issues: FieldIssue[] = (b.detail as Array<Record<string, unknown>>).map((d) => ({
      loc: Array.isArray(d.loc) ? (d.loc as unknown[]).filter((p) => p !== 'body').join('.') : '',
      msg: String(d.msg ?? 'Invalid value').replace(/^Value error, /, ''),
    }))
    return new ApiError(res.status, 'VALIDATION_ERROR', 'The request failed validation.', b.detail, issues)
  }
  if (b && typeof b.detail === 'string') {
    return new ApiError(res.status, `HTTP_${res.status}`, b.detail)
  }
  return new ApiError(res.status, `HTTP_${res.status}`, res.statusText || 'Request failed')
}

export interface RequestOptions {
  signal?: AbortSignal
  query?: Record<string, string | number | boolean | null | undefined>
  json?: unknown
  form?: FormData
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT'
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  const url = `${API_BASE_URL}${path}`
  if (!query) return url
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v !== null && v !== undefined && v !== '') params.set(k, String(v))
  }
  const qs = params.toString()
  return qs ? `${url}?${qs}` : url
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { signal, query, json, form } = opts
  const method = opts.method ?? (json !== undefined || form ? 'POST' : 'GET')
  const headers: Record<string, string> = { Accept: 'application/json' }
  let body: BodyInit | undefined
  if (json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(json)
  } else if (form) {
    body = form // browser sets multipart boundary
  }
  let res: Response
  try {
    // Same-origin by default (cookies sent automatically); 'include' only matters for a cross-origin base URL.
    res = await fetch(buildUrl(path, query), { method, headers, body, signal, credentials: API_BASE_URL ? 'include' : 'same-origin' })
  } catch (e) {
    if (isAbortError(e)) throw e
    throw new ApiError(
      0,
      'NETWORK_ERROR',
      'Cannot reach the LedgerTwin API. Check that the backend is running and the proxy target is correct.',
    )
  }
  if (!res.ok) {
    const err = await toApiError(res)
    // A rejected session on a protected call means the sign-in expired. Auth endpoints report their own errors.
    if (err.status === 401 && !path.includes('/auth/') && onUnauthorized) onUnauthorized()
    throw err
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function describeError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.issues.length) return e.issues.map((i) => (i.loc ? `${i.loc}: ${i.msg}` : i.msg)).join(' · ')
    return e.message
  }
  return e instanceof Error ? e.message : 'Unexpected error'
}

/** Fetches a file response with the session cookie and saves it (used for report & ZIP downloads). */
export async function downloadFile(
  path: string,
  filename: string,
  query?: RequestOptions['query'],
  opts?: { method?: 'GET' | 'POST'; json?: unknown; signal?: AbortSignal },
): Promise<void> {
  const method = opts?.method ?? 'GET'
  const headers: Record<string, string> = {}
  let body: BodyInit | undefined
  if (opts?.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.json)
  }
  let res: Response
  try {
    res = await fetch(buildUrl(path, query), {
      method,
      headers,
      body,
      signal: opts?.signal,
      credentials: API_BASE_URL ? 'include' : 'same-origin',
    })
  } catch (e) {
    if (isAbortError(e)) throw e
    throw new ApiError(
      0,
      'NETWORK_ERROR',
      'Cannot reach the LedgerTwin API. Check that the backend is running and the proxy target is correct.',
    )
  }
  if (!res.ok) {
    const err = await toApiError(res)
    if (err.status === 401 && !path.includes('/auth/') && onUnauthorized) onUnauthorized()
    throw err
  }
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}
