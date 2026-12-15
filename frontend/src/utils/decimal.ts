/**
 * Exact decimal helpers operating on the backend's string-encoded Decimal values.
 *
 * LedgerTwin never performs financial calculations in the browser. These helpers
 * only (a) compare/sort values, (b) shift a decimal point textually (percent <-> fraction)
 * and (c) sum backend values for the one dashboard aggregate that has no endpoint.
 * All of them use BigInt so no binary floating point is involved.
 */

export type DecimalString = string

const DECIMAL_RE = /^[+-]?(\d+(\.\d*)?|\.\d+)$/

export function isDecimalString(value: unknown): value is DecimalString {
  return typeof value === 'string' && DECIMAL_RE.test(value.trim())
}

interface Parsed {
  neg: boolean
  digits: bigint // |value| * 10^scale
  scale: number
}

function parse(value: string): Parsed {
  const v = value.trim()
  if (!DECIMAL_RE.test(v)) throw new Error(`Invalid decimal: "${value}"`)
  const neg = v.startsWith('-')
  const body = v.replace(/^[+-]/, '')
  const [i = '0', f = ''] = body.split('.')
  return { neg, digits: BigInt((i || '0') + f), scale: f.length }
}

function signed(p: Parsed, scale: number): bigint {
  const d = p.digits * 10n ** BigInt(scale - p.scale)
  return p.neg ? -d : d
}

export function compareDecimal(a: string, b: string): number {
  const pa = parse(a)
  const pb = parse(b)
  const scale = Math.max(pa.scale, pb.scale)
  const x = signed(pa, scale)
  const y = signed(pb, scale)
  return x < y ? -1 : x > y ? 1 : 0
}

export function isZeroDecimal(value: string): boolean {
  return compareDecimal(value, '0') === 0
}

export function signOf(value: string): -1 | 0 | 1 {
  return compareDecimal(value, '0') as -1 | 0 | 1
}

function fromScaled(n: bigint, scale: number): string {
  const neg = n < 0n
  const abs = (neg ? -n : n).toString().padStart(scale + 1, '0')
  const int = abs.slice(0, abs.length - scale)
  const frac = scale > 0 ? abs.slice(abs.length - scale) : ''
  return `${neg ? '-' : ''}${int}${frac ? '.' + frac : ''}`
}

/** Exact sum of decimal strings (used only for the dashboard principal aggregate). */
export function sumDecimals(values: string[]): string {
  if (values.length === 0) return '0'
  const parsed = values.map(parse)
  const scale = Math.max(...parsed.map((p) => p.scale))
  const total = parsed.reduce((acc, p) => acc + signed(p, scale), 0n)
  return fromScaled(total, scale)
}

/** Move the decimal point textually, e.g. shiftDecimal("0.10", 2) === "10.00". Exact. */
export function shiftDecimal(value: string, places: number): string {
  const p = parse(value)
  let scale = p.scale - places
  let digits = signed(p, p.scale)
  if (scale < 0) {
    digits = digits * 10n ** BigInt(-scale)
    scale = 0
  }
  return fromScaled(digits, scale)
}

/** "10" / "8.25" (percent) -> "0.10" / "0.0825" (the fraction the API expects). Exact, textual. */
export function percentToFraction(percent: string): string {
  return normalizeDecimal(shiftDecimal(percent.trim(), -2), 2)
}

/** "0.10" (API fraction) -> "10" (percent shown in a form). Exact, textual. */
export function fractionToPercent(fraction: string): string {
  return normalizeDecimal(shiftDecimal(fraction.trim(), 2))
}

/** Strip redundant trailing zeros but keep at least `min` fraction digits. */
export function normalizeDecimal(value: string, min = 0): string {
  const [i = '0', f = ''] = value.trim().split('.')
  let frac = f.replace(/0+$/, '')
  while (frac.length < min) frac += '0'
  return frac ? `${i}.${frac}` : i
}

/**
 * Lossy conversion ONLY for plotting chart geometry. Never used for displayed
 * amounts: tooltips and tables always show the original backend string.
 */
export function toChartNumber(value: string | null | undefined): number | null {
  if (value == null || !isDecimalString(value)) return null
  return Number(value)
}
