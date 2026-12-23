import { useState } from 'react'
import { AlertTriangle, Building2, CheckCircle2, Landmark, Layers, Scale, Sparkles } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Badge, Button, Input, Panel } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { Money } from '../components/common/Money'
import { useMutation } from '../hooks/useMutation'
import { useAuth } from '../context/AuthContext'
import { colendingApi } from '../services/api'
import { describeError } from '../services/http'
import { compareDecimal, isDecimalString } from '../utils/decimal'
import { formatDate } from '../utils/format'
import type { CoLendingReconcileRequest, CoLendingReconcileResponse, CoLendingSchedulePeriod } from '../types/rules'

export default function CoLending() {
  const { canWrite } = useAuth()
  const [loanId, setLoanId] = useState('CLM-DEMO-10L')
  const [principal, setPrincipal] = useState('1000000.00')
  const [tenure, setTenure] = useState('12')
  const [bankShare, setBankShare] = useState('80')
  const [nbfcShare, setNbfcShare] = useState('20')
  const [bankRate, setBankRate] = useState('10.00')
  const [nbfcRate, setNbfcRate] = useState('16.00')
  const [servicingFee, setServicingFee] = useState('1.00')
  const [fundingLag, setFundingLag] = useState('10')
  const [smaLag, setSmaLag] = useState('1')
  const [disbDate, setDisbDate] = useState('2026-01-01')
  const [firstPayDate, setFirstPayDate] = useState('2026-02-01')
  const [localErr, setLocalErr] = useState<string | null>(null)
  const [res, setRes] = useState<CoLendingReconcileResponse | undefined>(undefined)

  const mut = useMutation((signal, body: CoLendingReconcileRequest) => colendingApi.reconcile(body, { signal }))

  const loadDemo = () => {
    setLoanId('CLM-DEMO-10L')
    setPrincipal('1000000.00')
    setTenure('12')
    setBankShare('80')
    setNbfcShare('20')
    setBankRate('10.00')
    setNbfcRate('16.00')
    setServicingFee('1.00')
    setFundingLag('10')
    setSmaLag('1')
    setDisbDate('2026-01-01')
    setFirstPayDate('2026-02-01')
    setLocalErr(null)
  }

  const handleBankShareChange = (val: string) => {
    setBankShare(val)
    if (isDecimalString(val) && compareDecimal(val, '0') > 0 && compareDecimal(val, '90') <= 0) {
      const rem = 100 - Number(val)
      if (Number.isInteger(rem)) setNbfcShare(String(rem))
    }
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setLocalErr(null)
    if (!loanId.trim()) return setLocalErr('Loan ID is required.')
    if (!isDecimalString(principal) || compareDecimal(principal, '0') <= 0) return setLocalErr('Principal must be > 0.')
    if (!isDecimalString(bankShare) || !isDecimalString(nbfcShare)) return setLocalErr('Enter numeric split percentages.')
    if (compareDecimal(nbfcShare, '10') < 0) return setLocalErr('RBI Co-Lending Directions require NBFC retained share >= 10%.')
    if (Number(bankShare) + Number(nbfcShare) !== 100) return setLocalErr('Bank share + NBFC share must equal 100%.')
    if (!isDecimalString(bankRate) || !isDecimalString(nbfcRate)) return setLocalErr('Enter valid annual interest rates.')
    const t = Number(tenure)
    if (!/^\d+$/.test(tenure) || t < 1 || t > 600) return setLocalErr('Tenure must be between 1 and 600 months.')

    const out = await mut.run({
      loan_id: loanId.trim(),
      principal_amount: principal.trim(),
      tenure_months: t,
      bank_share_pct: bankShare.trim(),
      nbfc_share_pct: nbfcShare.trim(),
      bank_rate_pct: bankRate.trim(),
      nbfc_rate_pct: nbfcRate.trim(),
      servicing_fee_pct: (servicingFee || '0.00').trim(),
      funding_lag_days: Number(fundingLag || '0'),
      sma_npa_sync_lag_business_days: Number(smaLag || '1'),
      disbursement_date: disbDate,
      first_payment_date: firstPayDate,
    })
    if (out) setRes(out)
  }

  return (
    <div className="space-y-6">
      <PageHeader
        folio="11"
        title="Quad-Twin Co-Lending"
        lede="Exact Python Decimal 4-ledger split aligned with RBI’s Jan 1, 2026 Co-Lending Directions and Ind AS 109 EIR/EIS reconciliation."
        actions={
          <Button type="button" variant="secondary" icon={<Sparkles className="h-4 w-4" />} onClick={loadDemo}>
            Load ₹10L 80:20 Demo
          </Button>
        }
      />

      <Panel eyebrow="Inputs · CLM parameters" title="Co-Lending Split & Regulatory Parameters">
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Input label="Loan ID" required value={loanId} onChange={(e) => setLoanId(e.target.value)} />
            <Input label="Principal amount (₹)" required inputMode="decimal" value={principal} onChange={(e) => setPrincipal(e.target.value)} />
            <Input label="Tenure (months)" required inputMode="numeric" value={tenure} onChange={(e) => setTenure(e.target.value)} />
            <Input label="Servicing fee (% p.a.)" inputMode="decimal" value={servicingFee} onChange={(e) => setServicingFee(e.target.value)} />
            <Input label="Partner Bank share (%)" required inputMode="decimal" value={bankShare} onChange={(e) => handleBankShareChange(e.target.value)} />
            <Input label="Originator NBFC share (%)" required inputMode="decimal" value={nbfcShare} onChange={(e) => setNbfcShare(e.target.value)} hint="Minimum 10% retained share" />
            <Input label="Partner Bank yield (% p.a.)" required inputMode="decimal" value={bankRate} onChange={(e) => setBankRate(e.target.value)} />
            <Input label="Originator NBFC yield (% p.a.)" required inputMode="decimal" value={nbfcRate} onChange={(e) => setNbfcRate(e.target.value)} />
            <Input label="Funding window lag (days)" inputMode="numeric" value={fundingLag} onChange={(e) => setFundingLag(e.target.value)} hint="Must be ≤ 15 days" />
            <Input label="SMA/NPA sync lag (business days)" inputMode="numeric" value={smaLag} onChange={(e) => setSmaLag(e.target.value)} hint="Must be ≤ 1 business day" />
            <Input label="Disbursement date" type="date" value={disbDate} onChange={(e) => setDisbDate(e.target.value)} />
            <Input label="First payment date" type="date" value={firstPayDate} onChange={(e) => setFirstPayDate(e.target.value)} />
          </div>
          {Boolean(localErr || mut.error) && (
            <p role="alert" className="rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
              {localErr ?? describeError(mut.error)}
            </p>
          )}
          <div className="flex justify-end">
            <Button type="submit" variant="primary" loading={mut.pending} disabled={!canWrite}>
              Reconcile Quad-Twin Ledgers
            </Button>
          </div>
        </form>
      </Panel>

      {res && (
        <>
          <div className="grid gap-4 md:grid-cols-2">
            {/* 1. Borrower Contractual Twin */}
            <Panel
              eyebrow="Twin 1 · Contractual"
              title="Borrower Contractual Twin"
              actions={<Badge tone="neutral">{res.borrower_contractual_twin.blended_annual_rate_pct}% blended</Badge>}
            >
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <p className="text-xs text-mauve-ink">Monthly EMI</p>
                  <p className="mt-0.5 text-lg font-semibold text-ink"><Money value={res.borrower_contractual_twin.emi_amount} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Month-1 Borrower Interest</p>
                  <p className="mt-0.5 text-lg font-semibold text-ink"><Money value={res.borrower_contractual_twin.month_1_interest} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Total Interest (Tenure)</p>
                  <p className="mt-0.5 font-semibold text-ink"><Money value={res.borrower_contractual_twin.total_interest} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Total Payable</p>
                  <p className="mt-0.5 font-semibold text-ink"><Money value={res.borrower_contractual_twin.total_payable} /></p>
                </div>
              </div>
            </Panel>

            {/* 2. Originator NBFC Twin */}
            <Panel
              eyebrow="Twin 2 · Originator"
              title="Originator NBFC Twin"
              actions={
                <Badge tone={res.originator_nbfc_twin.retention_minimum_10pct_compliant ? 'ok' : 'crit'}>
                  <Building2 className="h-3 w-3" aria-hidden />
                  {res.originator_nbfc_twin.retained_share_pct}% retained
                </Badge>
              }
            >
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <p className="text-xs text-mauve-ink">Retained Principal</p>
                  <p className="mt-0.5 text-lg font-semibold text-ink"><Money value={res.originator_nbfc_twin.retained_principal} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Month-1 NBFC Interest ({res.originator_nbfc_twin.effective_interest_share_pct}%)</p>
                  <p className="mt-0.5 text-lg font-semibold text-ok"><Money value={res.originator_nbfc_twin.month_1_interest} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">NBFC Contractual Yield</p>
                  <p className="mt-0.5 font-semibold text-ink">{res.originator_nbfc_twin.nbfc_rate_pct}% p.a.</p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Month-1 Servicing Fee</p>
                  <p className="mt-0.5 font-semibold text-ink"><Money value={res.originator_nbfc_twin.month_1_servicing_fee} /></p>
                </div>
              </div>
            </Panel>

            {/* 3. Partner Bank Twin */}
            <Panel
              eyebrow="Twin 3 · Partner Bank"
              title="Partner Bank Twin"
              actions={
                <Badge tone="neutral">
                  <Landmark className="h-3 w-3" aria-hidden />
                  {res.partner_bank_twin.funded_share_pct}% funded
                </Badge>
              }
            >
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <p className="text-xs text-mauve-ink">Funded Principal</p>
                  <p className="mt-0.5 text-lg font-semibold text-ink"><Money value={res.partner_bank_twin.funded_principal} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Month-1 Bank Interest ({res.partner_bank_twin.effective_interest_share_pct}%)</p>
                  <p className="mt-0.5 text-lg font-semibold text-info"><Money value={res.partner_bank_twin.month_1_interest} /></p>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">15-Day Funding Window</p>
                  <div className="mt-1">
                    <Badge tone={res.partner_bank_twin.funding_window_15d_compliant ? 'ok' : 'crit'}>
                      {res.partner_bank_twin.funding_window_15d_compliant ? (
                        <CheckCircle2 className="h-3 w-3" aria-hidden />
                      ) : (
                        <AlertTriangle className="h-3 w-3" aria-hidden />
                      )}
                      {res.partner_bank_twin.funding_lag_days}d ({res.partner_bank_twin.funding_window_15d_compliant ? 'Compliant' : 'Breach'})
                    </Badge>
                  </div>
                </div>
                <div>
                  <p className="text-xs text-mauve-ink">Next-Day SMA/NPA Mirroring</p>
                  <div className="mt-1">
                    <Badge tone={res.partner_bank_twin.next_working_day_sma_npa_compliant ? 'ok' : 'crit'}>
                      {res.partner_bank_twin.sma_npa_sync_lag_business_days}d ({res.partner_bank_twin.next_working_day_sma_npa_compliant ? 'Compliant' : 'Delayed'})
                    </Badge>
                  </div>
                </div>
              </div>
            </Panel>

            {/* 4. Ind AS 109 Summary Twin */}
            <Panel
              eyebrow="Twin 4 · Accounting & Audit"
              title="Ind AS 109 Summary Twin"
              actions={
                <Badge tone="warn">
                  <Scale className="h-3 w-3" aria-hidden />
                  Rounding Δ ₹{res.ind_as_109_summary_twin.month_1_rounding_delta}
                </Badge>
              }
            >
              <div className="space-y-3 text-sm">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <p className="text-xs text-mauve-ink">Borrower M1 Interest</p>
                    <p className="font-semibold text-ink"><Money value={res.ind_as_109_summary_twin.month_1_borrower_interest} /></p>
                  </div>
                  <div>
                    <p className="text-xs text-mauve-ink">Bank + NBFC M1 Sum</p>
                    <p className="font-semibold text-ink"><Money value={res.ind_as_109_summary_twin.month_1_bank_plus_nbfc_interest} /></p>
                  </div>
                </div>
                <p className="text-xs leading-relaxed text-mauve-ink">{res.ind_as_109_summary_twin.eir_eis_allocation_note}</p>
                <div className="rounded-lg border border-warn/35 bg-warn-bg p-3 text-xs">
                  <p className="font-semibold text-warn">Naive Principal-Split Misallocation Contrast</p>
                  <p className="mt-1 text-ink">{res.ind_as_109_summary_twin.naive_split_comparison.warning}</p>
                  <p className="mt-1 text-mauve-ink">
                    Naive Bank: ₹{res.ind_as_109_summary_twin.naive_split_comparison.naive_bank_interest} vs Naive NBFC: ₹{res.ind_as_109_summary_twin.naive_split_comparison.naive_nbfc_interest}
                  </p>
                </div>
              </div>
            </Panel>
          </div>

          <Panel
            eyebrow="First 12 instalments"
            title="Co-Lending Schedule Preview"
            actions={<Badge tone="neutral"><Layers className="h-3 w-3" aria-hidden /> {res.run_id}</Badge>}
            bodyClassName="!px-4 sm:!px-5"
          >
            <DataTable<CoLendingSchedulePeriod>
              caption="Co-lending schedule preview"
              rows={res.schedule_preview}
              rowKey={(r) => String(r.instalment_number)}
              columns={[
                { key: 'n', header: '#', render: (r) => <span className="num">{r.instalment_number}</span> },
                { key: 'dt', header: 'Due date', render: (r) => formatDate(r.due_date) },
                { key: 'emi', header: 'Borrower EMI', align: 'right', render: (r) => <Money value={r.borrower_emi} /> },
                { key: 'bint', header: 'Borrower Int', align: 'right', render: (r) => <Money value={r.borrower_interest} /> },
                { key: 'bank', header: 'Bank Int', align: 'right', render: (r) => <Money value={r.bank_interest} /> },
                { key: 'nbfc', header: 'NBFC Int', align: 'right', render: (r) => <Money value={r.nbfc_interest} /> },
                { key: 'delta', header: 'Rounding Δ', align: 'right', render: (r) => <Money value={r.rounding_delta} signed variance /> },
              ]}
            />
          </Panel>
        </>
      )}
    </div>
  )
}
