import { Badge, type Tone } from './ui'
import { humanize } from '../../utils/format'
import type {
  ExceptionConfidence,
  ExceptionSeverity,
  ImportStatus,
  MatchConfidence,
  MatchStatus,
  ReconciliationStatus,
} from '../../types/api'

export function StatusBadge({ status }: { status: ReconciliationStatus | string }) {
  const map: Record<string, [Tone, string]> = {
    RECONCILED_CLEAN: ['ok', 'Reconciled clean'],
    RECONCILED_WITH_EXCEPTIONS: ['warn', 'Exceptions found'],
    FAILED: ['crit', 'Failed'],
  }
  const [tone, label] = map[status] ?? ['neutral', humanize(status)]
  return (
    <Badge tone={tone} dot>
      {label}
    </Badge>
  )
}

export function SeverityBadge({ severity }: { severity: ExceptionSeverity }) {
  const tone: Tone = severity === 'HIGH' ? 'crit' : severity === 'MEDIUM' ? 'warn' : severity === 'LOW' ? 'rose' : 'neutral'
  return (
    <Badge tone={tone} dot>
      {humanize(severity)}
    </Badge>
  )
}

export function ConfidenceBadge({ level }: { level: MatchConfidence | ExceptionConfidence | null | undefined }) {
  if (!level) return <span className="text-mauve">—</span>
  const tone: Tone = level === 'EXACT' ? 'ok' : level === 'HIGH' ? 'rose' : level === 'MEDIUM' ? 'warn' : 'neutral'
  return <Badge tone={tone}>{humanize(level)}</Badge>
}

/**
 * Group match statuses EXACTLY as the backend counts them (backend/app/services/matching/service.py),
 * so on-screen tab counts always reconcile with matched_count / unmatched_*_count on the run.
 *  - matched:            EXACT, WITHIN_TOLERANCE, LATE, PARTIAL, AGGREGATE, EXCESS, MULTI_INSTALMENT,
 *                        REVERSED, MATCHED_REFUND, MATCHED_FEE, INTEREST_CONFIRMED
 *  - unmatched_posted:   UNMATCHED_POSTED + ambiguous reversal/refund/principal-adjustment + duplicate-suspected
 *  - unmatched_expected: UNMATCHED_EXPECTED
 *  - info:               INFO_INITIAL_BALANCE, NOT_YET_DUE, EXCLUDED_BY_SCOPE (not counted by the backend)
 */
export type MatchGroup = 'matched' | 'unmatched_expected' | 'unmatched_posted' | 'info'
export function matchGroup(s: MatchStatus): MatchGroup {
  switch (s) {
    case 'EXACT':
    case 'WITHIN_TOLERANCE':
    case 'LATE':
    case 'PARTIAL':
    case 'AGGREGATE':
    case 'EXCESS':
    case 'MULTI_INSTALMENT':
    case 'REVERSED':
    case 'MATCHED_REFUND':
    case 'MATCHED_FEE':
    case 'INTEREST_CONFIRMED':
      return 'matched'
    case 'UNMATCHED_EXPECTED':
      return 'unmatched_expected'
    case 'UNMATCHED_POSTED':
    case 'AMBIGUOUS_REVERSAL':
    case 'AMBIGUOUS_REFUND':
    case 'AMBIGUOUS_PRINCIPAL_ADJUSTMENT':
    case 'DUPLICATE_SUSPECTED':
      return 'unmatched_posted'
    default:
      return 'info'
  }
}
export function MatchStatusBadge({ status }: { status: MatchStatus }) {
  const g = matchGroup(status)
  const warn = status === 'PARTIAL' || status === 'LATE' || status === 'EXCESS'
  const review = status.startsWith('AMBIGUOUS') || status === 'DUPLICATE_SUSPECTED'
  const tone: Tone = g === 'matched' ? (status === 'REVERSED' ? 'rose' : warn ? 'warn' : 'ok') : review ? 'warn' : g === 'info' ? 'neutral' : 'crit'
  return <Badge tone={tone}>{humanize(status)}</Badge>
}

export function ImportStatusBadge({ status }: { status: ImportStatus }) {
  const tone: Tone = status === 'COMPLETED' ? 'ok' : status === 'FAILED' ? 'crit' : 'warn'
  return (
    <Badge tone={tone} dot>
      {humanize(status)}
    </Badge>
  )
}
