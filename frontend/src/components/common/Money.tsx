import { EM_DASH, formatAmount } from '../../utils/format'
import { signOf, isDecimalString } from '../../utils/decimal'

interface Props {
  value: string | null | undefined
  currency?: string | null
  /** Show +/− sign for variances. */
  signed?: boolean
  /** Colour variances: positive/negative non-zero amounts get warning tones. */
  variance?: boolean
  className?: string
}

/** Renders a backend Decimal string. Never parses it into a float. */
export function Money({ value, currency = 'INR', signed, variance, className = '' }: Props) {
  if (value == null || value === '' || !isDecimalString(value)) {
    return (
      <span className={`num text-mauve ${className}`} title="Value unavailable">
        {EM_DASH}
      </span>
    )
  }
  let tone = ''
  if (variance) {
    const s = signOf(value)
    tone = s === 0 ? 'text-mauve-ink' : s < 0 ? 'text-crit' : 'text-warn'
  }
  return (
    <span className={`num whitespace-nowrap ${tone} ${className}`} title={value}>
      {formatAmount(value, currency, { signed })}
    </span>
  )
}
