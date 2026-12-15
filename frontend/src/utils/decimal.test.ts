import { describe, expect, it } from 'vitest'
import { compareDecimal, shiftDecimal, sumDecimals, normalizeDecimal, percentToFraction, fractionToPercent } from './decimal'
import { formatMoney, formatRate, formatDate, parseBackendDate, humanize } from './format'

describe('decimal', () => {
  it('compares exactly where floats would fail', () => {
    expect(compareDecimal('0.1', '0.10')).toBe(0)
    expect(compareDecimal('16133.59', '16133.590000001')).toBe(-1)
    expect(compareDecimal('-1.5', '1.5')).toBe(-1)
  })
  it('sums exactly (0.1 + 0.2 === 0.3)', () => {
    expect(sumDecimals(['0.1', '0.2'])).toBe('0.3')
    expect(sumDecimals(['500000.00', '1000.00'])).toBe('501000.00')
  })
  it('shifts decimal point textually', () => {
    expect(shiftDecimal('0.10', 2)).toBe('10')
    expect(shiftDecimal('10', -2)).toBe('0.10')
    expect(shiftDecimal('0.0825', 2)).toBe('8.25')
  })
  it('normalizes', () => {
    expect(normalizeDecimal('10.500', 2)).toBe('10.50')
    expect(normalizeDecimal('10', 2)).toBe('10.00')
  })
})

describe('rate conversion (form <-> API)', () => {
  it('percent -> API fraction', () => {
    expect(percentToFraction('10')).toBe('0.10')
    expect(percentToFraction('8.25')).toBe('0.0825')
    expect(percentToFraction('0')).toBe('0.00')
    expect(percentToFraction('100')).toBe('1.00')
  })
  it('API fraction -> percent and round-trips', () => {
    expect(fractionToPercent('0.10')).toBe('10')
    expect(fractionToPercent('0.0825')).toBe('8.25')
    expect(fractionToPercent(percentToFraction('7.5'))).toBe('7.5')
  })
})

describe('format', () => {
  it('uses Indian grouping', () => {
    expect(formatMoney('500000.00')).toBe('₹5,00,000.00')
    expect(formatMoney('16133.59')).toBe('₹16,133.59')
    expect(formatMoney('12345678.9')).toBe('₹1,23,45,678.90')
    expect(formatMoney('999')).toBe('₹999.00')
  })
  it('handles signs, zero and null safely', () => {
    expect(formatMoney('-16133.59')).toBe('−₹16,133.59')
    expect(formatMoney('36806.63', { signed: true })).toBe('+₹36,806.63')
    expect(formatMoney('0.00', { signed: true })).toBe('₹0.00')
    expect(formatMoney(null)).toBe('—')
    expect(formatMoney('abc')).toBe('—')
  })
  it('preserves precision beyond 2 digits', () => {
    expect(formatMoney('1.123456')).toBe('₹1.123456')
  })
  it('formats rates and dates without timezone drift', () => {
    expect(formatRate('0.10')).toBe('10.00%')
    expect(formatDate('2026-02-01')).toBe('01 Feb 2026')
  })
  it('humanizes enums and keeps acronyms', () => {
    expect(humanize('SCHEDULED_EMI')).toBe('Scheduled EMI')
    expect(humanize('RECONCILED_WITH_EXCEPTIONS')).toBe('Reconciled with exceptions')
    expect(humanize(null)).toBe('—')
  })
  it('treats zone-less backend datetimes as UTC', () => {
    expect(parseBackendDate('2026-12-14T14:40:53.187375').toISOString()).toBe('2026-12-14T14:40:53.187Z')
  })
})
