import { useState } from 'react'
import { Lock } from 'lucide-react'
import { api } from '../../services/api'
import { ApiError } from '../../services/http'
import { useMutation } from '../../hooks/useMutation'
import { useLocalStorage } from '../../hooks/useLocalStorage'
import { useToast } from '../../context/ToastContext'
import { useConfirm } from '../common/Overlays'
import { useAuth } from '../../context/AuthContext'
import { Badge, Button, Input, Select, Textarea, type Tone } from '../common/ui'
import { formatDateTime, humanize } from '../../utils/format'
import type { ReviewerDecision, ReviewerDecisionStatus } from '../../types/api'

export const DECISIONS: Array<[ReviewerDecisionStatus, string]> = [
  ['ACKNOWLEDGED', 'Acknowledged'],
  ['EXPLAINED_TIMING_OR_ROUNDING', 'Explained — timing or rounding'],
  ['LENDER_ADJUSTMENT_REQUESTED', 'Lender adjustment requested'],
  ['BORROWER_CLARIFICATION_NEEDED', 'Borrower clarification needed'],
  ['ESCALATED_FOR_AUDIT_REVIEW', 'Escalated for audit review'],
  ['RESOLVED', 'Resolved'],
]
export const decisionTone = (s: ReviewerDecisionStatus): Tone =>
  s === 'RESOLVED' ? 'ok' : s === 'ESCALATED_FOR_AUDIT_REVIEW' ? 'crit' : s === 'ACKNOWLEDGED' ? 'neutral' : s === 'EXPLAINED_TIMING_OR_ROUNDING' ? 'rose' : 'warn'

export function DecisionBadge({ status }: { status: ReviewerDecisionStatus }) {
  return <Badge tone={decisionTone(status)}>{DECISIONS.find((d) => d[0] === status)?.[1] ?? humanize(status)}</Badge>
}

export function DecisionList({ decisions, empty }: { decisions: ReviewerDecision[]; empty?: string }) {
  if (decisions.length === 0) return <p className="text-sm text-mauve-ink">{empty ?? 'No reviewer decisions recorded.'}</p>
  return (
    <ol className="relative space-y-4 border-l border-rose/50 pl-5">
      {decisions.map((d) => (
        <li key={d.decision_id} className="relative">
          <span className="absolute -left-[1.62rem] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-paper bg-rose-deep" aria-hidden />
          <div className="flex flex-wrap items-center gap-2">
            <DecisionBadge status={d.decision_status} />
            <span className="text-xs font-medium text-wine">{d.reviewer_id}</span>
            <span className="text-xs text-mauve-ink">{formatDateTime(d.created_at)}</span>
          </div>
          <p className="mt-1 text-sm leading-relaxed text-ink">{d.rationale}</p>
          <p className="mono-id mt-0.5 text-mauve-ink">
            {d.decision_id}
            {d.exception_id ? ` · on ${d.exception_id}` : ' · run-level'}
          </p>
          {typeof d.evidence_notes?.note === 'string' && <p className="mt-1 rounded bg-soft/60 px-2 py-1 text-xs text-mauve-ink">Evidence note: {d.evidence_notes.note}</p>}
        </li>
      ))}
    </ol>
  )
}

export function DecisionForm({ runId, exceptionId, onRecorded }: { runId: string; exceptionId?: string | null; onRecorded: (d: ReviewerDecision) => void }) {
  const toast = useToast()
  const confirm = useConfirm()
  const { canWrite } = useAuth()
  const [reviewer, setReviewer] = useLocalStorage('lt.reviewer', '')
  const [status, setStatus] = useState<ReviewerDecisionStatus>('ACKNOWLEDGED')
  const [rationale, setRationale] = useState('')
  const [note, setNote] = useState('')
  const [touched, setTouched] = useState(false)
  const rec = useMutation((signal, body: Parameters<typeof api.recordReviewerDecision>[1]) => api.recordReviewerDecision(runId, body, { signal }))

  const errs = {
    reviewer: !reviewer.trim() ? 'Reviewer ID is required.' : reviewer.trim().length > 64 ? 'Maximum 64 characters.' : undefined,
    rationale: !rationale.trim() ? 'A rationale is required.' : rationale.length > 1000 ? 'Maximum 1000 characters.' : undefined,
  }
  const serverErr = rec.error instanceof ApiError ? rec.error : undefined

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (errs.reviewer || errs.rationale) return
    const ok = await confirm({
      title: 'Record this decision?',
      body: (
        <>
          <p>Reviewer decisions are <strong>append-only</strong>. Once recorded it cannot be edited or deleted; a later decision can supersede it in the history.</p>
          <p className="mt-2">{exceptionId ? <>Applies to discrepancy <span className="mono-id">{exceptionId}</span>.</> : 'Applies to the whole reconciliation run.'}</p>
        </>
      ),
      confirmLabel: 'Record decision',
    })
    if (!ok) return
    const d = await rec.run({
      reviewer_id: reviewer.trim(),
      decision_status: status,
      rationale: rationale.trim(),
      exception_id: exceptionId ?? null,
      evidence_notes: note.trim() ? { note: note.trim() } : {},
    })
    if (d) {
      toast.success('Decision recorded', `${d.decision_id} · appended to the audit trail`)
      setRationale('')
      setNote('')
      setTouched(false)
      onRecorded(d)
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3 rounded-md border border-hairline bg-soft/60 p-4">
      <p className="flex items-center gap-1.5 text-xs text-mauve-ink"><Lock className="h-3.5 w-3.5" aria-hidden /> Immutable — recorded decisions are never altered.</p>
      {serverErr && <div role="alert" className="rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">{serverErr.issues.length ? serverErr.issues.map((i) => `${i.loc}: ${i.msg}`).join(' · ') : serverErr.message}</div>}
      <div className="grid gap-3 sm:grid-cols-2">
        <Input label="Reviewer ID" required value={reviewer} onChange={(e) => setReviewer(e.target.value)} error={touched ? errs.reviewer : undefined} placeholder="e.g. a.sharma" />
        <Select label="Decision" value={status} onChange={(e) => setStatus(e.target.value as ReviewerDecisionStatus)}>
          {DECISIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>
      </div>
      <Textarea label="Rationale / remarks" required value={rationale} maxLength={1000} onChange={(e) => setRationale(e.target.value)} error={touched ? errs.rationale : undefined} hint={`${rationale.length}/1000`} />
      <Input label="Evidence note (optional)" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reference to supporting document, email, ticket…" />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" loading={rec.pending} disabled={!canWrite} title={canWrite ? undefined : 'Your role is read-only'}>Record decision</Button>
      </div>
    </form>
  )
}
