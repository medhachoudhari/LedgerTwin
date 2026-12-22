import { useEffect, useMemo, useRef, useState } from 'react'
import { Plus, Trash2, Wand2 } from 'lucide-react'
import { api } from '../../services/api'
import { ApiError, describeError } from '../../services/http'
import { useMutation } from '../../hooks/useMutation'
import { isDecimalString, compareDecimal, percentToFraction, fractionToPercent } from '../../utils/decimal'
import type { Contract, ContractCreateRequest, DayCountConvention, FeeType, PaymentAllocationOrder, RoundingMode } from '../../types/api'
import { Button, Input, Select } from '../common/ui'

interface FeeRow {
  fee_code: string
  fee_type: FeeType
  amount: string
  description: string
}
interface FormState {
  contract_id: string
  principal_amount: string
  ratePercent: string
  tenure_months: string
  disbursement_date: string
  first_payment_date: string
  currency: string
  rounding_mode: RoundingMode
  monetary_precision: string
  payment_allocation_order: PaymentAllocationOrder
  fees: FeeRow[]
}

const EMPTY: FormState = {
  contract_id: '',
  principal_amount: '',
  ratePercent: '',
  tenure_months: '',
  disbursement_date: '',
  first_payment_date: '',
  currency: 'INR',
  rounding_mode: 'ROUND_HALF_UP',
  monetary_precision: '2',
  payment_allocation_order: 'FEES_INTEREST_PRINCIPAL',
  fees: [],
}

const ROUNDING: RoundingMode[] = ['ROUND_HALF_UP', 'ROUND_HALF_EVEN', 'ROUND_DOWN', 'ROUND_UP']
const ALLOCATION: PaymentAllocationOrder[] = ['FEES_INTEREST_PRINCIPAL', 'INTEREST_FEES_PRINCIPAL', 'INTEREST_PRINCIPAL_FEES', 'PRINCIPAL_FIRST']
const FEE_TYPES: FeeType[] = ['PROCESSING_FEE', 'LATE_PAYMENT_FEE', 'BOUNCE_FEE', 'PREPAYMENT_FEE', 'OTHER_FEE']
const label = (s: string) => s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())

type Errors = Record<string, string>

function validate(f: FormState): Errors {
  const e: Errors = {}
  const id = f.contract_id.trim()
  if (!id) e.contract_id = 'Contract ID is required.'
  else if (id.length > 64) e.contract_id = 'Maximum 64 characters.'
  if (!isDecimalString(f.principal_amount)) e.principal_amount = 'Enter a decimal amount, e.g. 500000.00.'
  else if (compareDecimal(f.principal_amount, '0') <= 0) e.principal_amount = 'Principal must be greater than zero.'
  if (!isDecimalString(f.ratePercent)) e.ratePercent = 'Enter a percentage, e.g. 10 or 8.25.'
  else if (compareDecimal(f.ratePercent, '0') < 0 || compareDecimal(f.ratePercent, '100') > 0) e.ratePercent = 'Rate must be between 0 and 100%.'
  const n = Number(f.tenure_months)
  if (!/^\d+$/.test(f.tenure_months) || n < 1 || n > 600) e.tenure_months = 'Whole months, 1 to 600.'
  if (!f.disbursement_date) e.disbursement_date = 'Required.'
  if (!f.first_payment_date) e.first_payment_date = 'Required.'
  else if (f.disbursement_date && f.first_payment_date <= f.disbursement_date) e.first_payment_date = 'Must be after the disbursement date.'
  else if (f.disbursement_date) {
    const gapDays = Math.round((Date.parse(`${f.first_payment_date}T00:00:00Z`) - Date.parse(`${f.disbursement_date}T00:00:00Z`)) / 86_400_000)
    if (gapDays > 366) e.first_payment_date = 'First payment date cannot be more than 366 days after disbursement.'
  }
  if (!/^[A-Za-z]{3}$/.test(f.currency)) e.currency = 'Three-letter code, e.g. INR.'
  const p = Number(f.monetary_precision)
  if (!/^\d+$/.test(f.monetary_precision) || p < 0 || p > 6) e.monetary_precision = 'Integer 0 to 6.'
  f.fees.forEach((fee, i) => {
    if (!fee.fee_code.trim()) e[`fee.${i}.fee_code`] = 'Fee code required.'
    if (!isDecimalString(fee.amount) || compareDecimal(fee.amount, '0') < 0) e[`fee.${i}.amount`] = 'Amount ≥ 0.'
  })
  return e
}

export function ContractForm({
  onCreated,
  onCancel,
  onOpenExisting,
}: {
  onCreated: (c: Contract) => void
  onCancel: () => void
  onOpenExisting?: (contractId: string) => Promise<void>
}) {
  const [f, setF] = useState<FormState>(EMPTY)
  const [touched, setTouched] = useState(false)
  const [openingExisting, setOpeningExisting] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const errors = useMemo(() => validate(f), [f])
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }))

  const create = useMutation((signal, body: ContractCreateRequest) => api.createContract(body, { signal }))
  const serverErr = create.error instanceof ApiError ? create.error : undefined
  // Map FastAPI field issues back onto inputs.
  const serverFieldErrors: Errors = {}
  serverErr?.issues.forEach((i) => {
    serverFieldErrors[i.loc.replace('annual_interest_rate', 'ratePercent')] = i.msg
  })
  const err = (k: string) => (touched ? errors[k] : undefined) ?? serverFieldErrors[k]
  const validationMessages = touched ? Object.values(errors) : []

  useEffect(() => {
    if (!create.error) return
    const field = formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')
    field?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [create.error])

  const submit = async (ev: React.FormEvent) => {
    ev.preventDefault()
    setTouched(true)
    if (Object.keys(errors).length) {
      requestAnimationFrame(() => {
        const field = formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')
        field?.scrollIntoView({ behavior: 'smooth', block: 'center' })
        field?.focus()
      })
      return
    }
    const body: ContractCreateRequest = {
      contract_id: f.contract_id.trim(),
      principal_amount: f.principal_amount.trim(),
      // percent -> fraction using exact textual decimal shift (no float math)
      annual_interest_rate: percentToFraction(f.ratePercent),
      tenure_months: Number(f.tenure_months),
      disbursement_date: f.disbursement_date,
      first_payment_date: f.first_payment_date,
      payment_frequency: 'MONTHLY',
      currency: f.currency.toUpperCase(),
      day_count_convention: 'EQUAL_MONTHLY' as DayCountConvention,
      rounding_policy: { rounding_mode: f.rounding_mode, monetary_precision: Number(f.monetary_precision) },
      payment_allocation_order: f.payment_allocation_order,
      applicable_fees: f.fees.map((x) => ({
        fee_code: x.fee_code.trim(),
        fee_type: x.fee_type,
        amount: x.amount.trim(),
        currency: f.currency.toUpperCase(),
        description: x.description.trim() || null,
      })),
    }
    const c = await create.run(body)
    if (c) onCreated(c)
  }

  const prefill = async () => {
    try {
      const res = await fetch('/samples/synthetic_fixed_rate_loan_001.json')
      const j = (await res.json()).contract
      // Functional update: never clobber a contract ID the user typed while the sample loaded.
      setF((s) => ({
        ...EMPTY,
        contract_id: s.contract_id.trim() ? s.contract_id : String(j.contract_id),
        principal_amount: j.principal_amount,
        ratePercent: fractionToPercent(j.annual_interest_rate),
        tenure_months: String(j.tenure_months),
        disbursement_date: j.disbursement_date,
        first_payment_date: j.first_payment_date,
        currency: j.currency,
        rounding_mode: j.rounding_policy.rounding_mode,
        monetary_precision: String(j.rounding_policy.monetary_precision),
        payment_allocation_order: j.payment_allocation_order,
        fees: s.fees,
      }))
    } catch {
      /* sample unavailable */
    }
  }

  const openExisting = async () => {
    if (!onOpenExisting || !f.contract_id.trim()) return
    setOpeningExisting(true)
    try {
      await onOpenExisting(f.contract_id.trim())
    } finally {
      setOpeningExisting(false)
    }
  }

  const errorBanner = create.error ? (
    <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-sm text-crit">
      {serverErr && serverErr.issues.length > 0 ? (
        <>
          The backend rejected this contract:
          <ul className="mt-1 list-disc pl-5 text-xs">
            {serverErr.issues.map((i, k) => (
              <li key={k}>
                <span className="mono-id">{i.loc}</span> — {i.msg}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>
            {describeError(create.error)}
            {serverErr?.code === 'CONTRACT_ALREADY_EXISTS' &&
              ' Choose a different contract ID, or open the existing contract directly.'}
          </span>
          {serverErr?.code === 'CONTRACT_ALREADY_EXISTS' && onOpenExisting && (
            <Button type="button" size="sm" variant="secondary" loading={openingExisting} onClick={openExisting}>
              Open existing contract
            </Button>
          )}
        </div>
      )}
    </div>
  ) : validationMessages.length > 0 ? (
    <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
      Please fix {validationMessages.length} {validationMessages.length === 1 ? 'field' : 'fields'} highlighted above before registering.
    </div>
  ) : null

  return (
    <form ref={formRef} onSubmit={submit} noValidate className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-dashed border-rose/60 bg-soft/40 px-3 py-2 text-xs text-mauve-ink">
        <span>Every term is explicit — LedgerTwin never substitutes silent defaults for contractual terms.</span>
        <button type="button" onClick={prefill} className="inline-flex items-center gap-1 font-medium text-rose-deep hover:underline">
          <Wand2 className="h-3.5 w-3.5" /> Prefill synthetic sample
        </button>
      </div>

      {errorBanner}

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="eyebrow mb-3">Contractual terms</legend>
        <Input label="Contract ID" required value={f.contract_id} onChange={(e) => set('contract_id', e.target.value)} error={err('contract_id')} placeholder="e.g. LN-2026-00417" className="sm:col-span-2" autoComplete="off" />
        <Input label="Principal amount" required inputMode="decimal" value={f.principal_amount} onChange={(e) => set('principal_amount', e.target.value)} error={err('principal_amount')} placeholder="500000.00" hint="Sent to the backend as an exact decimal string." />
        <Input label="Annual interest rate (%)" required inputMode="decimal" value={f.ratePercent} onChange={(e) => set('ratePercent', e.target.value)} error={err('ratePercent') ?? serverFieldErrors['annual_interest_rate']} placeholder="10" hint="Converted to the fraction the API expects (10 → 0.10). For a floating-rate loan enter the rate stated at sanction: it is informational only, and the floating calculation uses the benchmark and spread you confirm under Floating-Rate Verification." />
        <Input label="Tenure (months)" required inputMode="numeric" value={f.tenure_months} onChange={(e) => set('tenure_months', e.target.value)} error={err('tenure_months')} placeholder="36" />
        <Input label="Currency" required maxLength={3} value={f.currency} onChange={(e) => set('currency', e.target.value.toUpperCase())} error={err('currency')} />
        <Input label="Disbursement date" required type="date" value={f.disbursement_date} onChange={(e) => set('disbursement_date', e.target.value)} error={err('disbursement_date')} />
        <Input label="First payment date" required type="date" value={f.first_payment_date} onChange={(e) => set('first_payment_date', e.target.value)} error={err('first_payment_date')} />
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="eyebrow mb-3">Calculation policy</legend>
        <Select label="Payment frequency" value="MONTHLY" disabled hint="Only MONTHLY is implemented by the backend.">
          <option>Monthly</option>
        </Select>
        <Select label="Day-count convention" value="EQUAL_MONTHLY" disabled hint="The fixed-rate engine supports only this convention. For a floating-rate loan the actual day count (ACT/365, ACT/360, 30/360) is set in its rate terms under Floating-Rate Verification.">
          <option>Equal monthly</option>
        </Select>
        <Select label="Rounding mode" value={f.rounding_mode} onChange={(e) => set('rounding_mode', e.target.value as RoundingMode)}>
          {ROUNDING.map((r) => (
            <option key={r} value={r}>{label(r)}</option>
          ))}
        </Select>
        <Input label="Monetary precision" inputMode="numeric" value={f.monetary_precision} onChange={(e) => set('monetary_precision', e.target.value)} error={err('monetary_precision')} hint="Decimal places, 0–6." />
        <Select label="Payment allocation order" className="sm:col-span-2" value={f.payment_allocation_order} onChange={(e) => set('payment_allocation_order', e.target.value as PaymentAllocationOrder)} hint="Order in which a payment clears fees, interest and principal.">
          {ALLOCATION.map((r) => (
            <option key={r} value={r}>{label(r)}</option>
          ))}
        </Select>
      </fieldset>

      <fieldset>
        <div className="mb-3 flex items-center justify-between">
          <legend className="eyebrow">Origination &amp; contractual fees</legend>
          <Button type="button" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => set('fees', [...f.fees, { fee_code: '', fee_type: 'PROCESSING_FEE', amount: '', description: '' }])}>
            Add fee
          </Button>
        </div>
        {f.fees.length === 0 && <p className="text-xs text-mauve-ink">No fees. Add a fee if the contract specifies a processing or other contractual charge.</p>}
        <div className="space-y-3">
          {f.fees.map((fee, i) => {
            const upd = (patch: Partial<FeeRow>) => set('fees', f.fees.map((x, j) => (j === i ? { ...x, ...patch } : x)))
            return (
              <div key={i} className="grid gap-3 rounded-md border border-hairline bg-soft/60 p-3 sm:grid-cols-[1fr_1fr_1fr_auto]">
                <Input label="Fee code" required value={fee.fee_code} onChange={(e) => upd({ fee_code: e.target.value })} error={err(`fee.${i}.fee_code`)} />
                <Select label="Fee type" value={fee.fee_type} onChange={(e) => upd({ fee_type: e.target.value as FeeType })}>
                  {FEE_TYPES.map((t) => (
                    <option key={t} value={t}>{label(t)}</option>
                  ))}
                </Select>
                <Input label="Amount" required inputMode="decimal" value={fee.amount} onChange={(e) => upd({ amount: e.target.value })} error={err(`fee.${i}.amount`)} />
                <button type="button" onClick={() => set('fees', f.fees.filter((_, j) => j !== i))} className="mt-6 grid h-10 w-10 place-items-center rounded-md text-crit hover:bg-crit-bg" aria-label={`Remove fee ${i + 1}`}>
                  <Trash2 className="h-4 w-4" />
                </button>
                <Input label="Description" value={fee.description} onChange={(e) => upd({ description: e.target.value })} className="sm:col-span-4" />
              </div>
            )
          })}
        </div>
      </fieldset>

      <p className="text-xs text-mauve-ink">
        Grace period, amount tolerance and date tolerance are applied from the backend&rsquo;s configured defaults and shown on the contract once created.
      </p>

      {errorBanner}

      <div className="flex justify-end gap-2 border-t border-hairline pt-4">
        <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button type="submit" variant="primary" loading={create.pending}>Register contract</Button>
      </div>
    </form>
  )
}
