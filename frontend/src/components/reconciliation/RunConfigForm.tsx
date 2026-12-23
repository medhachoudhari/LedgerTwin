import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, Circle, Play } from 'lucide-react'
import { api } from '../../services/api'
import { ApiError } from '../../services/http'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useConfirm } from '../common/Overlays'
import { useAuth } from '../../context/AuthContext'
import { Button, Input, Select } from '../common/ui'
import { isDecimalString, compareDecimal } from '../../utils/decimal'
import { formatDate, formatDateTime } from '../../utils/format'
import type {
  AmbiguousReversalPolicy, Contract, DisbursementMode, ExcessPaymentHandling, ProcessingFeeTreatment,
  ReconcileRequest, ReconciliationRun, ShadowLedgerRunSummary,
} from '../../types/api'

const DISB: Array<[DisbursementMode, string, string]> = [
  ['ASSUMED_DISBURSED_ON_CONTRACT_DATE', 'Assume disbursed on contract date', 'The statement need not show the disbursement.'],
  ['VERIFY_DISBURSEMENT_POSTING', 'Verify disbursement posting', 'The disbursement must appear in the lender statement.'],
]
const FEE: Array<[ProcessingFeeTreatment, string, string]> = [
  ['NOT_IN_STATEMENT_SCOPE', 'Not in statement scope', 'Processing fee is excluded from reconciliation.'],
  ['BILLED_SEPARATELY', 'Billed separately', 'Expect the fee as its own statement charge.'],
  ['DEDUCTED_FROM_DISBURSEMENT', 'Deducted from disbursement', 'Fee was netted off at disbursement.'],
]
const EXCESS: Array<[ExcessPaymentHandling, string, string]> = [
  ['HOLD_UNALLOCATED', 'Hold unallocated (safe default)', 'Overpayments are held as unapplied credit; principal is not reduced.'],
  ['PRINCIPAL_CURTAILMENT', 'Principal curtailment', 'Overpayments reduce principal.'],
  ['ADVANCE_INSTALMENT_RESERVE', 'Advance instalment reserve', 'Overpayments are reserved against future instalments.'],
]
const REV: Array<[AmbiguousReversalPolicy, string, string]> = [
  ['FLAG_AMBIGUOUS_FOR_REVIEW', 'Flag for review (safe default)', 'Ambiguous reversals are left for a human decision.'],
  ['MATCH_MOST_RECENT_LIFO', 'Match most recent (LIFO)', 'Pair an ambiguous reversal with the most recent payment.'],
]
const today = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function Check({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-2 text-xs">
      {ok ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" aria-hidden /> : <Circle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-mauve" aria-hidden />}
      <span className={ok ? 'text-ink' : 'text-mauve-ink'}>{children}</span>
    </li>
  )
}

export function RunConfigForm({ contract, onDone }: { contract: Contract; onDone: (run: ReconciliationRun) => void }) {
  const confirm = useConfirm()
  const id = contract.contract_id
  const { canWrite } = useAuth()
  const pre = useAsync(async (signal) => {
    const [sl, tx] = await Promise.all([
      api.listShadowLedgerRuns(id, { signal }).catch((e) => { if (e instanceof ApiError && e.isNotFound) return { runs: [] as ShadowLedgerRunSummary[] }; throw e }),
      api.listTransactions(id, {}, { signal }),
    ])
    const batches = [...new Set(tx.transactions.map((t) => t.ingestion_batch_id))]
    return { shadowRuns: sl.runs, txCount: tx.total_count, batches }
  }, [id])

  const [asOf, setAsOf] = useState(today())
  const [shadowId, setShadowId] = useState('')
  const [batchId, setBatchId] = useState('')
  const [disb, setDisb] = useState<DisbursementMode>('ASSUMED_DISBURSED_ON_CONTRACT_DATE')
  const [fee, setFee] = useState<ProcessingFeeTreatment>('NOT_IN_STATEMENT_SCOPE')
  const [excess, setExcess] = useState<ExcessPaymentHandling>('HOLD_UNALLOCATED')
  const [rev, setRev] = useState<AmbiguousReversalPolicy>('FLAG_AMBIGUOUS_FOR_REVIEW')
  const [grace, setGrace] = useState('')
  const [tol, setTol] = useState('')
  const [dtol, setDtol] = useState('')
  const [touched, setTouched] = useState(false)

  const errors = useMemo(() => {
    const e: Record<string, string> = {}
    if (!asOf) e.asOf = 'Required.'
    else if (asOf < contract.disbursement_date) e.asOf = `Must be on or after the disbursement date (${formatDate(contract.disbursement_date)}).`
    if (grace && (!/^\d+$/.test(grace) || Number(grace) > 365)) e.grace = 'Whole days, 0–365.'
    if (dtol && (!/^\d+$/.test(dtol) || Number(dtol) > 365)) e.dtol = 'Whole days, 0–365.'
    if (tol && (!isDecimalString(tol) || compareDecimal(tol, '0') < 0)) e.tol = 'Decimal amount ≥ 0.'
    return e
  }, [asOf, grace, tol, dtol, contract.disbursement_date])

  const run = useMutation((signal, body: ReconcileRequest) => api.reconcile(id, body, { signal }))
  const noShadow = pre.data ? pre.data.shadowRuns.length === 0 : false
  const serverErr = run.error instanceof ApiError ? run.error : undefined

  const start = async () => {
    setTouched(true)
    if (Object.keys(errors).length) return
    const ok = await confirm({
      title: 'Start reconciliation?',
      body: (
        <>
          <p>Expected ledger and lender transactions for <span className="mono-id">{id}</span> will be matched as of <strong>{formatDate(asOf)}</strong>.</p>
          <p className="mt-2">This creates a new immutable run. Earlier runs and reviewer decisions are never changed.</p>
        </>
      ),
      confirmLabel: 'Start reconciliation',
    })
    if (!ok) return
    const body: ReconcileRequest = {
      as_of_date: asOf,
      shadow_ledger_run_id: shadowId || null,
      ingestion_batch_id: batchId || null,
      disbursement_mode: disb,
      processing_fee_treatment: fee,
      excess_payment_handling: excess,
      ambiguous_reversal_policy: rev,
      principal_adjustment_mode: 'FLAG_FOR_REVIEW',
      grace_period_days: grace ? Number(grace) : null,
      amount_tolerance: tol ? tol.trim() : null,
      date_tolerance_days: dtol ? Number(dtol) : null,
    }
    const r = await run.run(body)
    if (r) onDone(r)
  }
  const d = (list: Array<[string, string, string]>, v: string) => list.find((x) => x[0] === v)?.[2]

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_17rem]">
      <div className="space-y-5">
        {serverErr && (
          <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-sm text-crit">
            <p className="font-medium">{serverErr.code === 'VALIDATION_ERROR' ? 'The backend rejected the settings:' : serverErr.message}</p>
            {serverErr.issues.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs">{serverErr.issues.map((i, k) => <li key={k}><span className="mono-id">{i.loc}</span> — {i.msg}</li>)}</ul>}
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="As-of date" required type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} error={touched ? errors.asOf : undefined} hint="Instalments due on or before this date are expected to be paid." />
          <Select label="Shadow Ledger run" value={shadowId} onChange={(e) => setShadowId(e.target.value)} hint="Defaults to the latest run.">
            <option value="">Latest run</option>
            {pre.data?.shadowRuns.map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id} · {formatDateTime(r.generated_at)}</option>)}
          </Select>
          <Select label="Statement scope" value={batchId} onChange={(e) => setBatchId(e.target.value)} className="sm:col-span-2" hint="Reconcile every imported transaction, or one import batch on its own.">
            <option value="">All imported transactions ({pre.data?.txCount ?? '…'})</option>
            {pre.data?.batches.map((b) => <option key={b} value={b}>Batch {b}</option>)}
          </Select>
        </div>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="eyebrow mb-3">Treatment policies</legend>
          <Select label="Disbursement" value={disb} onChange={(e) => setDisb(e.target.value as DisbursementMode)} hint={d(DISB, disb)}>
            {DISB.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          <Select label="Processing fee" value={fee} onChange={(e) => setFee(e.target.value as ProcessingFeeTreatment)} hint={d(FEE, fee)}>
            {FEE.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          <Select label="Excess payments" value={excess} onChange={(e) => setExcess(e.target.value as ExcessPaymentHandling)} hint={d(EXCESS, excess)}>
            {EXCESS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          <Select label="Ambiguous reversals" value={rev} onChange={(e) => setRev(e.target.value as AmbiguousReversalPolicy)} hint={d(REV, rev)}>
            {REV.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
        </fieldset>

        <details className="rounded-md border border-hairline bg-soft/60">
          <summary className="cursor-pointer select-none px-3 py-2.5 text-sm font-medium text-wine">
            Tolerance overrides <span className="text-xs font-normal text-mauve-ink">— default to the contract policy</span>
          </summary>
          <div className="grid gap-4 border-t border-hairline p-3 sm:grid-cols-3">
            <Input label="Grace period (days)" inputMode="numeric" value={grace} onChange={(e) => setGrace(e.target.value)} placeholder={String(contract.calculation_policy.grace_period_days)} error={touched ? errors.grace : undefined} />
            <Input label="Amount tolerance" inputMode="decimal" value={tol} onChange={(e) => setTol(e.target.value)} placeholder={contract.calculation_policy.amount_tolerance} error={touched ? errors.tol : undefined} />
            <Input label="Date tolerance (days)" inputMode="numeric" value={dtol} onChange={(e) => setDtol(e.target.value)} placeholder={String(contract.calculation_policy.date_tolerance_days)} error={touched ? errors.dtol : undefined} />
          </div>
        </details>

        <div className="flex justify-end">
          <Button variant="primary" icon={<Play className="h-4 w-4" />} loading={run.pending} disabled={noShadow || pre.loading || !canWrite} onClick={start}>
            Start reconciliation
          </Button>
        </div>
      </div>

      <aside className="h-fit rounded-md border border-hairline bg-soft/30 p-4">
        <p className="eyebrow mb-3">Before you run</p>
        <ul className="space-y-2.5">
          <Check ok={!!pre.data?.shadowRuns.length}>
            {pre.data?.shadowRuns.length ? `${pre.data.shadowRuns.length} Shadow Ledger run${pre.data.shadowRuns.length > 1 ? 's' : ''}` : <>No Shadow Ledger — <Link className="font-medium text-rose-deep underline" to="/shadow-ledger">generate one</Link></>}
          </Check>
          <Check ok={!!pre.data?.txCount}>
            {pre.data?.txCount ? `${pre.data.txCount} imported transaction${pre.data.txCount > 1 ? 's' : ''}` : <>No statement imported — <Link className="font-medium text-rose-deep underline" to="/import">import one</Link>. Running now flags every expected payment as missing.</>}
          </Check>
        </ul>
      </aside>
    </div>
  )
}
