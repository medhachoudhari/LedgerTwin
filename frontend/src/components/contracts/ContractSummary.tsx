import type { Contract } from '../../types/api'
import { formatAmount, formatDate, formatDateTime, formatRate, humanize } from '../../utils/format'
import { Money } from '../common/Money'
import { DataTable } from '../common/DataTable'
import { Badge, KeyValue, Panel } from '../common/ui'

export function ContractTerms({ c }: { c: Contract }) {
  return (
    <Panel eyebrow="Contractual terms" title="Loan terms" bodyClassName="space-y-5">
      <div className="grid gap-5 sm:grid-cols-3">
        <div>
          <p className="eyebrow">Principal</p>
          <p className="num mt-1 font-display text-3xl text-wine">{formatAmount(c.principal_amount, c.currency)}</p>
        </div>
        <div>
          <p className="eyebrow">Interest rate</p>
          <p className="num mt-1 font-display text-3xl text-wine">{formatRate(c.annual_interest_rate)}</p>
          <p className="text-xs text-mauve-ink">per annum, fixed</p>
        </div>
        <div>
          <p className="eyebrow">Tenure</p>
          <p className="num mt-1 font-display text-3xl text-wine">{c.tenure_months}<span className="ml-1 text-base text-mauve-ink">months</span></p>
        </div>
      </div>
      <KeyValue
        cols={3}
        items={[
          { k: 'Contract ID', v: <span className="mono-id">{c.contract_id}</span> },
          { k: 'Loan type', v: humanize(c.loan_type) },
          { k: 'Payment frequency', v: humanize(c.payment_frequency) },
          { k: 'Disbursement date', v: formatDate(c.disbursement_date) },
          { k: 'First payment date', v: formatDate(c.first_payment_date) },
          { k: 'Currency', v: c.currency },
          { k: 'Registered', v: formatDateTime(c.created_at) },
        ]}
      />
    </Panel>
  )
}

export function PolicyPanel({ c }: { c: Contract }) {
  const p = c.calculation_policy
  return (
    <Panel eyebrow="Calculation policy" title={<>Policy snapshot <Badge tone="rose" className="ml-1 align-middle">v{p.policy_version}</Badge></>}>
      <KeyValue
        cols={3}
        items={[
          { k: 'Day-count convention', v: humanize(p.day_count_convention) },
          { k: 'Rounding mode', v: humanize(p.rounding_mode) },
          { k: 'Monetary precision', v: `${p.monetary_precision} dp` },
          { k: 'Allocation order', v: humanize(p.payment_allocation_order) },
          { k: 'Grace period', v: `${p.grace_period_days} days` },
          { k: 'Date tolerance', v: `${p.date_tolerance_days} days` },
          { k: 'Amount tolerance', v: <Money value={p.amount_tolerance} currency={c.currency} /> },
        ]}
      />
    </Panel>
  )
}

export function FeesPanel({ c }: { c: Contract }) {
  return (
    <Panel eyebrow="Origination & contractual fees" title="Fees">
      <DataTable
        caption="Contractual fees"
        rows={c.applicable_fees}
        rowKey={(f) => f.fee_code}
        emptyTitle="No contractual fees"
        emptyBody="This contract defines no origination or other fees."
        columns={[
          { key: 'code', header: 'Fee code', render: (f) => <span className="mono-id">{f.fee_code}</span> },
          { key: 'type', header: 'Type', render: (f) => humanize(f.fee_type) },
          { key: 'amt', header: 'Amount', align: 'right', render: (f) => <Money value={f.amount} currency={f.currency} /> },
          { key: 'desc', header: 'Description', hideBelow: 'sm', render: (f) => f.description ?? '—' },
        ]}
      />
    </Panel>
  )
}
