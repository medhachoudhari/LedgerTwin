import { isDecimalString, normalizeDecimal, shiftDecimal } from './decimal'

export const EM_DASH = '—'

/** Indian digit grouping (3,2,2,...) applied to the integer part of a decimal string. */
function groupIndian(intPart: string): string {
  if (intPart.length <= 3) return intPart
  const last3 = intPart.slice(-3)
  const rest = intPart.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',')
  return `${rest},${last3}`
}

export interface MoneyOptions {
  /** Show an explicit + for positive values (variance columns). */
  signed?: boolean
  /** Currency symbol; defaults to the rupee sign. */
  symbol?: string
  /** Minimum fraction digits, never rounds the backend value. */
  minFraction?: number
}

/**
 * Format a backend Decimal string as INR with Indian grouping, e.g. ₹5,00,000.00.
 * The digits are only re-grouped, never re-rounded or re-computed.
 */
export function formatMoney(value: string | null | undefined, opts: MoneyOptions = {}): string {
  if (value == null || value === '') return EM_DASH
  if (!isDecimalString(value)) return EM_DASH
  const { signed = false, symbol = '₹', minFraction = 2 } = opts
  const norm = normalizeDecimal(value.trim(), minFraction)
  const neg = norm.startsWith('-')
  const body = norm.replace(/^[+-]/, '')
  const [i = '0', f] = body.split('.')
  const grouped = groupIndian(i.replace(/^0+(?=\d)/, ''))
  const isZero = /^0*(\.0*)?$/.test(body)
  const sign = neg && !isZero ? '−' : signed && !isZero ? '+' : ''
  return `${sign}${symbol}${grouped}${f ? '.' + f : ''}`
}

export function currencySymbol(code: string | null | undefined): string {
  switch (code) {
    case 'INR':
      return '₹'
    case 'USD':
      return '$'
    case 'EUR':
      return '€'
    case 'GBP':
      return '£'
    default:
      return code ? `${code} ` : '₹'
  }
}

/** Format an amount in the contract's currency (rupee grouping is applied for all). */
export function formatAmount(
  value: string | null | undefined,
  currency?: string | null,
  opts: MoneyOptions = {},
): string {
  return formatMoney(value, { ...opts, symbol: currencySymbol(currency ?? 'INR') })
}

/** annual_interest_rate is a fraction string ("0.10") -> "10.00%". Exact textual shift. */
export function formatRate(fraction: string | null | undefined): string {
  if (!fraction || !isDecimalString(fraction)) return EM_DASH
  return `${normalizeDecimal(shiftDecimal(fraction, 2), 2)}%`
}

/** Compact axis label for charts (display only; never for table values). */
export function formatCompactINR(n: number): string {
  const abs = Math.abs(n)
  const s = n < 0 ? '−' : ''
  if (abs >= 1e7) return `${s}₹${(abs / 1e7).toFixed(abs >= 1e8 ? 0 : 1)}Cr`
  if (abs >= 1e5) return `${s}₹${(abs / 1e5).toFixed(abs >= 1e6 ? 0 : 1)}L`
  if (abs >= 1e3) return `${s}₹${(abs / 1e3).toFixed(0)}K`
  return `${s}₹${abs.toFixed(0)}`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** ISO date (YYYY-MM-DD) -> "01 Feb 2026" without timezone shifting. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return EM_DASH
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!m) return iso
  return `${m[3]} ${MONTHS[Number(m[2]) - 1] ?? m[2]} ${m[1]}`
}

/**
 * Backend datetimes are UTC but some are serialised without a zone suffix.
 * Treat zone-less values as UTC so they render consistently.
 */
export function parseBackendDate(iso: string): Date {
  const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(iso)
  return new Date(hasZone ? iso : `${iso}Z`)
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return EM_DASH
  const d = parseBackendDate(iso)
  if (Number.isNaN(d.getTime())) return iso
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(d)
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

const ACRONYMS = new Set(['EMI', 'ID', 'UTR', 'INR', 'LIFO', 'FIFO', 'CSV', 'API'])

/** SCREAMING_SNAKE enum -> "Screaming snake" (known acronyms stay upper-case: "Scheduled EMI"). */
export function humanize(value: string | null | undefined): string {
  if (!value) return EM_DASH
  const words = value.split('_').map((w) => (ACRONYMS.has(w.toUpperCase()) ? w.toUpperCase() : w.toLowerCase()))
  const s = words.join(' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export function formatDays(n: number | null | undefined): string {
  if (n == null) return EM_DASH
  return `${n} day${Math.abs(n) === 1 ? '' : 's'}`
}
