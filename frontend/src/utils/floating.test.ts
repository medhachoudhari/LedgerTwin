import { describe, expect, it } from 'vitest'
import { benchmarkSeries, emptyForm, formFromTerms, impactSeries, interestSeries, isPercentInput, pctNumber, ratePct, termsRequest } from './floating'
import type { BenchmarkPoint, Impact, RateTerms, VerificationPeriod } from '../types/floating'

describe('rate terms form', () => {
  it('converts percent entries to exact API fractions without floats', () => {
    const f = { ...emptyForm(), spread_percent: '2.75', initial_rate_percent: '9.5' }
    const { body } = termsRequest(f)
    expect(body?.spread).toBe('0.0275')
    expect(body?.initial_rate).toBe('0.095')
  })
  it('omits blank fields so the backend can list them as missing', () => {
    const { body } = termsRequest({ ...emptyForm(), benchmark_name: 'TEST' })
    expect(body).toEqual({ benchmark_name: 'TEST', term_sources: {} })
  })
  it('accepts a negative spread but rejects a negative initial rate and bad numbers', () => {
    expect(termsRequest({ ...emptyForm(), spread_percent: '-0.25' }).body?.spread).toBe('-0.0025')
    expect(termsRequest({ ...emptyForm(), initial_rate_percent: '-1' }).problems).toHaveLength(1)
    expect(termsRequest({ ...emptyForm(), spread_percent: '2,75' }).problems).toHaveLength(1)
    expect(isPercentInput('1e3')).toBe(false)
  })
  it('validates whole-number ranges', () => {
    expect(termsRequest({ ...emptyForm(), reset_frequency_months: '0' }).problems).toHaveLength(1)
    expect(termsRequest({ ...emptyForm(), reference_lag_days: '3.5' }).problems).toHaveLength(1)
    expect(termsRequest({ ...emptyForm(), reset_frequency_months: '3', reference_lag_days: '0' }).body).toMatchObject({
      reset_frequency_months: 3, reference_lag_days: 0 })
  })
  it('keeps only sources that name a document', () => {
    const f = { ...emptyForm(), sources: { spread: { document: ' Sanction letter ', clause: ' 4.2 ' }, benchmark_name: { document: '' } } }
    expect(termsRequest(f).body?.term_sources).toEqual({ spread: { document: 'Sanction letter', clause: '4.2' } })
  })
  it('keeps document provenance (quote, page, document id) when terms are re-saved', () => {
    const src = { document: 'a.pdf', clause: '2.1', quote: 'spread of 2.75%', page: 3, document_id: 'DOC-1' }
    expect(termsRequest({ ...emptyForm(), sources: { spread: src } }).body?.term_sources.spread).toEqual(src)
  })
  it('round-trips saved terms into the form', () => {
    const t = { benchmark_name: 'TEST', spread: '0.0300', day_count: 'ACT_365', term_sources: {}, initial_rate: null } as unknown as RateTerms
    const f = formFromTerms(t)
    expect(f.spread_percent).toBe('3.00')
    expect(termsRequest(f).body?.spread).toBe('0.03')
  })
  it('formats rates exactly', () => {
    expect(ratePct('0.0925')).toBe('9.25%')
    expect(ratePct(null)).toBe('—')
  })
})

describe('chart data helpers', () => {
  it('turns rate fractions into percent numbers by an exact textual shift', () => {
    expect(pctNumber('0.0925')).toBe(9.25)
    expect(pctNumber('0.095')).toBe(9.5)
    expect(pctNumber(null)).toBeNull()
    expect(pctNumber('abc')).toBeNull()
  })
  it('builds the interest series and keeps periods without a charge as gaps, not zeros', () => {
    const periods = [
      { instalment_number: 1, due_date: '2025-02-01', expected_interest: '806.85', charged_interest: '840.82', expected_annual_rate: '0.095', implied_annual_rate: '0.0990' },
      { instalment_number: 2, due_date: '2025-03-01', expected_interest: '700.00', charged_interest: null, expected_annual_rate: '0.095', implied_annual_rate: null },
    ] as unknown as VerificationPeriod[]
    expect(interestSeries(periods)).toEqual([
      { n: 1, due: '2025-02-01', expected: 806.85, charged: 840.82, expectedRate: 9.5, impliedRate: 9.9 },
      { n: 2, due: '2025-03-01', expected: 700, charged: null, expectedRate: 9.5, impliedRate: null },
    ])
  })
  it('sorts benchmark points by effective date and keeps their sources', () => {
    const pts = [{ effective_date: '2025-04-01', rate_percent: '6.25', source_reference: 'b' }, { effective_date: '2025-01-01', rate_percent: '6.50', source_reference: 'a' }] as BenchmarkPoint[]
    expect(benchmarkSeries(pts)).toEqual([{ date: '2025-01-01', rate: 6.5, source: 'a' }, { date: '2025-04-01', rate: 6.25, source: 'b' }])
  })
  it('joins verified and estimated cumulative series on the instalment number', () => {
    const imp = {
      verified: { month_wise: [{ instalment_number: 1, due_date: 'd1', cumulative_difference: '10.00' }, { instalment_number: 2, due_date: 'd2', cumulative_difference: '25.50' }] },
      estimated_scenarios: [{ hypothesis_id: 'H-001', month_wise: [{ instalment_number: 2, due_date: 'd2', cumulative_estimated_effect: '24.00' }, { instalment_number: 1, due_date: 'd1', cumulative_estimated_effect: '9.00' }] }],
    } as unknown as Impact
    expect(impactSeries(imp)).toEqual([{ n: 1, due: 'd1', verified: 10, 'H-001': 9 }, { n: 2, due: 'd2', verified: 25.5, 'H-001': 24 }])
  })
})
