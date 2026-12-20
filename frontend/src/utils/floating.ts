import { isDecimalString, normalizeDecimal, percentToFraction, shiftDecimal, toChartNumber } from './decimal'
import type { BenchmarkPoint, DayCount, Impact, InitialRateBasis, RateTerms, RateTermsRequest, ResetEffect, TermSource, VerificationPeriod } from '../types/floating'

export const TERM_KEYS = [
  'benchmark_name', 'spread', 'day_count', 'reset_frequency_months', 'first_reset_date', 'reference_lag_days', 'reset_effect', 'initial_rate_basis',
] as const
export type TermKey = (typeof TERM_KEYS)[number] | 'initial_rate'

export const TERM_LABELS: Record<TermKey, string> = {
  benchmark_name: 'Benchmark', spread: 'Spread over benchmark', day_count: 'Day-count convention',
  reset_frequency_months: 'Reset frequency (months)', first_reset_date: 'First reset date',
  reference_lag_days: 'Benchmark reference lag (days)', reset_effect: 'Effect of a reset',
  initial_rate_basis: 'Rate before the first reset', initial_rate: 'Stated initial rate',
}

/** What the user types in the rate-terms form. Rates are PERCENT in the form and FRACTIONS on the API. */
export interface TermsForm {
  benchmark_name: string; spread_percent: string; day_count: DayCount | ''; reset_frequency_months: string
  first_reset_date: string; reference_lag_days: string; reset_effect: ResetEffect | ''
  initial_rate_basis: InitialRateBasis | ''; initial_rate_percent: string
  sources: Partial<Record<TermKey, TermSource>>
}

export const emptyForm = (): TermsForm => ({
  benchmark_name: '', spread_percent: '', day_count: '', reset_frequency_months: '', first_reset_date: '', reference_lag_days: '',
  reset_effect: '', initial_rate_basis: '', initial_rate_percent: '', sources: {},
})

export function formFromTerms(t: RateTerms): TermsForm {
  return {
    benchmark_name: t.benchmark_name ?? '',
    spread_percent: t.spread ? shiftDecimal(t.spread, 2) : '',
    day_count: t.day_count ?? '', reset_frequency_months: t.reset_frequency_months?.toString() ?? '',
    first_reset_date: t.first_reset_date ?? '', reference_lag_days: t.reference_lag_days?.toString() ?? '',
    reset_effect: t.reset_effect ?? '', initial_rate_basis: t.initial_rate_basis ?? '',
    initial_rate_percent: t.initial_rate ? shiftDecimal(t.initial_rate, 2) : '',
    sources: t.term_sources as TermsForm['sources'],
  }
}

/** A percent field is acceptable if it is a plain decimal (optional leading minus for spreads). */
export const isPercentInput = (v: string): boolean => /^-?\d+(\.\d+)?$/.test(v.trim())

/** Builds the API request. Blank fields are OMITTED so the backend lists them as missing rather than assuming. */
export function termsRequest(f: TermsForm): { body?: RateTermsRequest; problems: string[] } {
  const problems: string[] = []
  const body: RateTermsRequest = { term_sources: {} }
  if (f.benchmark_name.trim()) body.benchmark_name = f.benchmark_name.trim()
  if (f.spread_percent.trim()) {
    if (isPercentInput(f.spread_percent)) body.spread = percentToFraction(f.spread_percent)
    else problems.push('Spread must be a number in percent, for example 2.75.')
  }
  if (f.initial_rate_percent.trim()) {
    if (isPercentInput(f.initial_rate_percent) && !f.initial_rate_percent.trim().startsWith('-')) body.initial_rate = percentToFraction(f.initial_rate_percent)
    else problems.push('Initial rate must be a non-negative number in percent.')
  }
  if (f.day_count) body.day_count = f.day_count
  if (f.reset_effect) body.reset_effect = f.reset_effect
  if (f.initial_rate_basis) body.initial_rate_basis = f.initial_rate_basis
  if (f.first_reset_date) body.first_reset_date = f.first_reset_date
  for (const [k, v, lo, hi] of [
    ['reset_frequency_months', f.reset_frequency_months, 1, 60],
    ['reference_lag_days', f.reference_lag_days, 0, 365],
  ] as const) {
    if (!v.trim()) continue
    const n = Number(v)
    if (!Number.isInteger(n) || n < lo || n > hi) problems.push(`${TERM_LABELS[k]} must be a whole number from ${lo} to ${hi}.`)
    else body[k] = n
  }
  for (const [k, src] of Object.entries(f.sources)) {
    // Provenance captured from documents (quote, page, document id) is carried through unchanged when terms are re-saved.
    if (src && src.document.trim()) {
      body.term_sources[k] = {
        document: src.document.trim(),
        ...(src.clause?.trim() ? { clause: src.clause.trim() } : {}),
        ...(src.quote ? { quote: src.quote } : {}),
        ...(src.page ? { page: src.page } : {}),
        ...(src.document_id ? { document_id: src.document_id } : {}),
      }
    }
  }
  return { body: problems.length ? undefined : body, problems }
}

/** "0.0925" -> "9.25%". Exact textual shift; shows an em dash for missing values. */
export function ratePct(fraction: string | null | undefined): string {
  if (!fraction || !isDecimalString(fraction)) return '—'
  return `${normalizeDecimal(shiftDecimal(fraction, 2), 2)}%`
}

export const STATUS_TONE = {
  FITS_ALL_OBSERVED_PERIODS: 'ok', PARTIAL: 'warn', INSUFFICIENT_EVIDENCE: 'neutral', DOES_NOT_FIT: 'neutral',
} as const

export const STATUS_TEXT: Record<string, string> = {
  FITS_ALL_OBSERVED_PERIODS: 'Fits all observed periods', PARTIAL: 'Partial fit', DOES_NOT_FIT: 'Does not fit',
  INSUFFICIENT_EVIDENCE: 'Insufficient evidence',
}

/* ---------- chart data (display only: exact values stay in tables and tooltips as the API's decimal strings) ---------- */

/** Rate fraction string -> percent number for plotting, via an exact textual shift (no float arithmetic on money or rates). */
export const pctNumber = (fraction: string | null | undefined): number | null =>
  fraction && isDecimalString(fraction) ? toChartNumber(shiftDecimal(fraction, 2)) : null

export interface InterestPoint { n: number; due: string; expected: number | null; charged: number | null; expectedRate: number | null; impliedRate: number | null }
export function interestSeries(periods: VerificationPeriod[]): InterestPoint[] {
  return periods.map((p) => ({
    n: p.instalment_number, due: p.due_date, expected: toChartNumber(p.expected_interest), charged: toChartNumber(p.charged_interest),
    expectedRate: pctNumber(p.expected_annual_rate), impliedRate: pctNumber(p.implied_annual_rate),
  }))
}

export interface BenchmarkChartPoint { date: string; rate: number | null; source: string }
export function benchmarkSeries(points: BenchmarkPoint[]): BenchmarkChartPoint[] {
  return [...points].sort((a, b) => a.effective_date.localeCompare(b.effective_date))
    .map((p) => ({ date: p.effective_date, rate: toChartNumber(p.rate_percent), source: p.source_reference }))
}

/** Verified cumulative difference per instalment, joined with each estimated scenario's cumulative effect on the same axis. */
export function impactSeries(imp: Impact): Array<Record<string, number | string | null>> {
  const rows = new Map<number, Record<string, number | string | null>>()
  const row = (n: number, due: string) => rows.get(n) ?? (rows.set(n, { n, due }), rows.get(n)!)
  for (const m of imp.verified.month_wise) row(m.instalment_number, m.due_date).verified = toChartNumber(m.cumulative_difference)
  for (const s of imp.estimated_scenarios) for (const m of s.month_wise) row(m.instalment_number, m.due_date)[s.hypothesis_id] = toChartNumber(m.cumulative_estimated_effect)
  return [...rows.values()].sort((a, b) => (a.n as number) - (b.n as number))
}
