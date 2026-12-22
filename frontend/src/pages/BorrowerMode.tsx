import { useState, type ReactNode } from 'react'
import {
  AlertTriangle,
  BadgeIndianRupee,
  Calculator,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  Info,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Badge, Button, Input, Panel, Select } from '../components/common/ui'
import { Money } from '../components/common/Money'
import { useMutation } from '../hooks/useMutation'
import { borrowerApi } from '../services/api'
import { describeError } from '../services/http'
import { compareDecimal, isDecimalString } from '../utils/decimal'
import type {
  EMIBreakdownRequest,
  EMIBreakdownResponse,
  ForeclosureEstimateRequest,
  ForeclosureEstimateResponse,
  KFSCheckRequest,
  KFSCheckResponse,
} from '../types/borrower'

type BorrowerTab = 'cut' | 'kfs' | 'foreclosure' | 'docs'
type LoanCategory = 'personal' | 'vehicle' | 'education' | 'home'

const TOOLS: Array<{ id: BorrowerTab; title: string; subtitle: string; icon: ReactNode }> = [
  {
    id: 'cut',
    title: 'Monthly Cut Checker',
    subtitle: 'My bank cut ₹___ this month — where did it go?',
    icon: <BadgeIndianRupee className="h-5 w-5" aria-hidden />,
  },
  {
    id: 'kfs',
    title: 'Before-You-Take-a-Loan (KFS)',
    subtitle: 'Check true all-inclusive APR & hidden upfront fees',
    icon: <Calculator className="h-5 w-5" aria-hidden />,
  },
  {
    id: 'foreclosure',
    title: 'Early Closing Calculator',
    subtitle: 'Exact payoff & RBI zero-foreclosure-fee check',
    icon: <ShieldCheck className="h-5 w-5" aria-hidden />,
  },
  {
    id: 'docs',
    title: 'Loan Document Checklist',
    subtitle: 'Required papers for 4 common loan types',
    icon: <ClipboardCheck className="h-5 w-5" aria-hidden />,
  },
]

const DOCUMENT_GUIDES: Record<
  LoanCategory,
  {
    label: string
    summary: string
    sections: Array<{ title: string; items: string[] }>
    borrowerTip: string
  }
> = {
  personal: {
    label: 'Personal Loan',
    summary: 'Unsecured loan based on income and credit history. Ask for the Key Fact Statement (KFS) before signing.',
    sections: [
      {
        title: 'Identity & Address (KYC)',
        items: [
          'PAN Card (mandatory for loan processing)',
          'Aadhaar Card / Passport / Voter ID / Driving Licence',
          'Current address proof if different from Aadhaar (utility bill or rent agreement)',
        ],
      },
      {
        title: 'Income & Banking Proof',
        items: [
          'Last 3 months salary slips (or ITR + computation of income for self-employed)',
          'Last 6 months bank statement showing salary or business credits',
          'Form 16 / Employment ID or business registration certificate',
        ],
      },
      {
        title: 'Protection Documents to Keep',
        items: [
          'Key Fact Statement (KFS) showing net disbursement, APR, and cooling-off period',
          'Signed Sanction Letter with exact EMI date and bounce/penal fee table',
        ],
      },
    ],
    borrowerTip: 'Always verify whether processing fees + GST are deducted from disbursement—run them in the KFS Checker first.',
  },
  vehicle: {
    label: 'Bike / Vehicle Loan',
    summary: 'Secured against the vehicle (hypothecation). Verify insurance add-ons and dealer charges separately.',
    sections: [
      {
        title: 'Identity & Residence',
        items: [
          'PAN Card and Aadhaar Card',
          'Valid Driving Licence (commonly requested for two-wheeler / car loans)',
          'Address proof & passport-size photographs',
        ],
      },
      {
        title: 'Income & Banking',
        items: [
          'Last 3 months salary slips or last 2 years ITR (for self-employed)',
          'Last 3–6 months bank account statements',
        ],
      },
      {
        title: 'Vehicle & Dealer Papers',
        items: [
          'Dealer Proforma Invoice showing ex-showroom price, RTO, and insurance split',
          'Margin money / down-payment receipt',
          'Loan agreement & hypothecation details (Form 34 / RC endorsement after registration)',
        ],
      },
    ],
    borrowerTip: 'Check that dealer accessories or credit-shield insurance are not silently added into the financed loan principal.',
  },
  education: {
    label: 'Education Loan',
    summary: 'Usually involves a co-applicant (parent/guardian) and moratorium rules during the study period.',
    sections: [
      {
        title: 'Student & Admission Proof',
        items: [
          'Confirmed admission letter / offer from the university or institute',
          'Official fee schedule (tuition, hostel, exam & lab breakdown by semester/year)',
          'Academic mark sheets (10th, 12th, graduation, entrance exam scorecard)',
          'Student KYC (PAN, Aadhaar, Passport & visa for overseas study)',
        ],
      },
      {
        title: 'Co-Applicant (Parent / Guardian) Documents',
        items: [
          'Co-applicant PAN, Aadhaar, and address proof',
          'Last 3–6 months salary slips + Form 16, or 2–3 years ITR for business income',
          'Last 6 months bank statements of the co-applicant',
        ],
      },
      {
        title: 'Collateral & Moratorium Terms (if applicable)',
        items: [
          'Property / FD security documents (for loans above unsecured threshold)',
          'Sanction letter clearly stating simple vs compound interest during moratorium',
        ],
      },
    ],
    borrowerTip: 'Ask whether interest during the study moratorium is simple interest or compounded, and save every disbursement receipt.',
  },
  home: {
    label: 'Home Loan',
    summary: 'Long-tenure secured loan—most individual floating-rate home loans carry zero RBI foreclosure penalty.',
    sections: [
      {
        title: 'Applicant & Co-Applicant KYC + Income',
        items: [
          'PAN Card, Aadhaar, and address proof for all applicants',
          'Last 3–6 months salary slips & Form 16 (or 3 years ITR + audited P&L/balance sheet)',
          'Last 6–12 months bank statements + details of any ongoing EMIs',
        ],
      },
      {
        title: 'Property & Legal Chain Documents',
        items: [
          'Registered Sale Agreement / Allotment Letter & builder payment receipts',
          'Approved building plan & Occupancy / Completion Certificate (for ready property)',
          'Title deed chain (13–30 years link documents) & Encumbrance Certificate (EC)',
          'No-Objection Certificate (NOC) from society or builder, plus property tax receipts',
        ],
      },
      {
        title: 'Rate & Reset Protection Papers',
        items: [
          'Sanction letter stating benchmark (e.g., RBI Repo / EBLR), spread, and reset frequency',
          'KFS / amortisation schedule and every rate-reset notice received during the loan',
        ],
      },
    ],
    borrowerTip: 'For floating-rate individual home loans, keep your reset notices and check if repo cuts were passed on within the contractual reset cycle.',
  },
}

function MetricTile({ label, value, tone = 'neutral', hint }: { label: string; value: ReactNode; tone?: 'neutral' | 'ok' | 'warn' | 'crit'; hint?: string }) {
  const toneClass =
    tone === 'ok'
      ? 'border-ok/35 bg-ok-bg/60'
      : tone === 'warn'
        ? 'border-warn/35 bg-warn-bg/60'
        : tone === 'crit'
          ? 'border-crit/35 bg-crit-bg/60'
          : 'border-hairline bg-soft/60'
  return (
    <div className={`rounded-lg border p-3.5 ${toneClass}`}>
      <p className="text-xs uppercase tracking-wider text-mauve-ink">{label}</p>
      <div className="mt-1 text-xl font-semibold text-ink">{value}</div>
      {hint && <p className="mt-1 text-xs text-mauve-ink">{hint}</p>}
    </div>
  )
}

function MonthlyCutChecker() {
  const [principal, setPrincipal] = useState('500000.00')
  const [rate, setRate] = useState('10')
  const [tenure, setTenure] = useState('36')
  const [month, setMonth] = useState('1')
  const [deducted, setDeducted] = useState('16723.59')
  const [expectedCharges, setExpectedCharges] = useState('0.00')
  const [localErr, setLocalErr] = useState<string | null>(null)

  const [res, setRes] = useState<EMIBreakdownResponse | undefined>(undefined)

  const calc = useMutation((signal, body: EMIBreakdownRequest) => borrowerApi.emiBreakdown(body, { signal }))

  const runCheck = async (e: React.FormEvent) => {
    e.preventDefault()
    setLocalErr(null)
    if (!isDecimalString(principal) || compareDecimal(principal, '0') <= 0) return setLocalErr('Enter a positive loan amount.')
    if (!isDecimalString(rate) || compareDecimal(rate, '0') < 0 || compareDecimal(rate, '100') > 0) return setLocalErr('Enter an interest rate between 0% and 100%.')
    const t = Number(tenure)
    const m = Number(month)
    if (!/^\d+$/.test(tenure) || t < 1 || t > 600) return setLocalErr('Tenure must be between 1 and 600 months.')
    if (!/^\d+$/.test(month) || m < 1 || m > t) return setLocalErr(`Current EMI month must be between 1 and ${t}.`)
    if (!isDecimalString(deducted) || compareDecimal(deducted, '0') < 0) return setLocalErr('Enter the amount your bank deducted.')
    if (!isDecimalString(expectedCharges || '0') || compareDecimal(expectedCharges || '0', '0') < 0) return setLocalErr('Expected charges must be 0 or greater.')

    const out = await calc.run({
      principal: principal.trim(),
      annual_rate_pct: rate.trim(),
      tenure_months: t,
      months_elapsed: m,
      amount_deducted: deducted.trim(),
      expected_charges: (expectedCharges || '0.00').trim(),
    })
    if (out) setRes(out)
  }

  const statusTone = res?.status === 'MATCH' ? 'ok' : res?.status === 'OVERCHARGED' ? 'crit' : 'warn'
  const statusLabel = res?.status === 'MATCH' ? 'Exact Match' : res?.status === 'OVERCHARGED' ? 'Overcharged' : 'Under-deducted'

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
      <Panel eyebrow="Step 1 · Enter what your bank cut" title="Monthly Cut Checker">
        <form onSubmit={runCheck} className="space-y-4">
          <Input
            label="My bank cut ₹ this month"
            required
            inputMode="decimal"
            value={deducted}
            onChange={(e) => setDeducted(e.target.value)}
            hint="Enter the exact EMI/debit amount shown in your bank SMS or statement."
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <Input label="Original loan amount (₹)" required inputMode="decimal" value={principal} onChange={(e) => setPrincipal(e.target.value)} />
            <Input label="Interest rate (% p.a.)" required inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />
            <Input label="Total tenure (months)" required inputMode="numeric" value={tenure} onChange={(e) => setTenure(e.target.value)} />
            <Input label="Which EMI month is this?" required inputMode="numeric" value={month} onChange={(e) => setMonth(e.target.value)} hint="e.g. 1 for first EMI" />
          </div>
          <Input
            label="Known expected charges / GST (₹)"
            inputMode="decimal"
            value={expectedCharges}
            onChange={(e) => setExpectedCharges(e.target.value)}
            hint="Leave 0.00 unless you know a contractual charge was due this month."
          />
          {Boolean(localErr || calc.error) && (
            <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
              {localErr ?? describeError(calc.error)}
            </div>
          )}
          <Button type="submit" variant="primary" loading={calc.pending} className="w-full">
            Explain my deduction
          </Button>
        </form>
      </Panel>

      <Panel
        eyebrow="Step 2 · Plain-English breakdown"
        title="Where your money went"
        actions={res ? <Badge tone={statusTone} dot>{statusLabel}</Badge> : undefined}
      >
        {!res ? (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <BadgeIndianRupee className="mb-3 h-8 w-8 text-rose-deep" aria-hidden />
            <p className="font-display text-lg text-wine">Check if your monthly bank debit matches your loan math</p>
            <p className="mt-1 max-w-md text-sm text-mauve-ink">
              Enter what your bank deducted on the left to see how much reduced your principal, how much went to interest, and whether any extra fee or GST was tacked on.
            </p>
          </div>
        ) : (
          <div className="space-y-5">
            <div
              role="status"
              className={`rounded-lg border p-4 text-sm ${
                res.status === 'MATCH'
                  ? 'border-ok/35 bg-ok-bg text-ink'
                  : res.status === 'OVERCHARGED'
                    ? 'border-crit/35 bg-crit-bg text-ink'
                    : 'border-warn/35 bg-warn-bg text-ink'
              }`}
            >
              <div className="flex items-start gap-2.5">
                {res.status === 'MATCH' ? (
                  <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-ok" aria-hidden />
                ) : (
                  <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-crit" aria-hidden />
                )}
                <p className="leading-relaxed">{res.plain_language_summary}</p>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <MetricTile label="Expected EMI" value={<Money value={res.expected_emi} />} hint={`Month ${res.months_elapsed} of ${res.tenure_months}`} />
              <MetricTile label="Went to Principal" value={<Money value={res.principal_component} />} tone="ok" hint="Actually reduced your loan" />
              <MetricTile label="Went to Interest" value={<Money value={res.interest_component} />} hint="Bank's interest share" />
              <MetricTile
                label="Fees / GST / Extra"
                value={<Money value={res.variance} />}
                tone={res.status === 'MATCH' ? 'neutral' : res.status === 'OVERCHARGED' ? 'crit' : 'warn'}
                hint="Deducted minus expected EMI"
              />
            </div>

            <div className="grid gap-3 rounded-lg border border-hairline bg-soft/40 p-4 text-sm sm:grid-cols-3">
              <div>
                <p className="text-xs text-mauve-ink">Balance before this EMI</p>
                <p className="mt-0.5 font-semibold text-ink"><Money value={res.opening_balance} /></p>
              </div>
              <div>
                <p className="text-xs text-mauve-ink">Balance after this EMI</p>
                <p className="mt-0.5 font-semibold text-ink"><Money value={res.closing_balance} /></p>
              </div>
              <div>
                <p className="text-xs text-mauve-ink">Unexplained difference</p>
                <p className="mt-0.5 font-semibold text-ink"><Money value={res.unexplained_variance} /></p>
              </div>
            </div>
          </div>
        )}
      </Panel>
    </div>
  )
}

function KFSChecker() {
  const [principal, setPrincipal] = useState('20000.00')
  const [rate, setRate] = useState('15')
  const [tenure, setTenure] = useState('24')
  const [procFee, setProcFee] = useState('400.00')
  const [otherFee, setOtherFee] = useState('0.00')
  const [localErr, setLocalErr] = useState<string | null>(null)

  const [res, setRes] = useState<KFSCheckResponse | undefined>(undefined)

  const calc = useMutation((signal, body: KFSCheckRequest) => borrowerApi.kfsCheck(body, { signal }))

  const loadRbiExample = () => {
    setPrincipal('20000.00')
    setRate('15')
    setTenure('24')
    setProcFee('400.00')
    setOtherFee('0.00')
    setLocalErr(null)
  }

  const runCheck = async (e: React.FormEvent) => {
    e.preventDefault()
    setLocalErr(null)
    if (!isDecimalString(principal) || compareDecimal(principal, '0') <= 0) return setLocalErr('Enter a positive loan amount.')
    if (!isDecimalString(rate) || compareDecimal(rate, '0') < 0 || compareDecimal(rate, '100') > 0) return setLocalErr('Enter an interest rate between 0% and 100%.')
    const t = Number(tenure)
    if (!/^\d+$/.test(tenure) || t < 1 || t > 600) return setLocalErr('Tenure must be between 1 and 600 months.')
    if (!isDecimalString(procFee || '0') || compareDecimal(procFee || '0', '0') < 0) return setLocalErr('Processing fee must be 0 or greater.')
    if (!isDecimalString(otherFee || '0') || compareDecimal(otherFee || '0', '0') < 0) return setLocalErr('Other upfront fees must be 0 or greater.')

    const out = await calc.run({
      principal: principal.trim(),
      annual_rate_pct: rate.trim(),
      tenure_months: t,
      processing_fee: (procFee || '0.00').trim(),
      other_upfront_fees: (otherFee || '0.00').trim(),
    })
    if (out) setRes(out)
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
      <Panel
        eyebrow="Step 1 · Enter your loan offer"
        title="Before-You-Take-a-Loan (KFS)"
        actions={
          <button type="button" onClick={loadRbiExample} className="inline-flex items-center gap-1 text-xs font-medium text-rose-deep hover:underline">
            <Sparkles className="h-3.5 w-3.5" aria-hidden /> RBI worked example
          </button>
        }
      >
        <form onSubmit={runCheck} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <Input label="Sanctioned loan amount (₹)" required inputMode="decimal" value={principal} onChange={(e) => setPrincipal(e.target.value)} className="sm:col-span-2" />
            <Input label="Quoted interest rate (% p.a.)" required inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />
            <Input label="Tenure (months)" required inputMode="numeric" value={tenure} onChange={(e) => setTenure(e.target.value)} />
            <Input label="Processing fee (₹)" inputMode="decimal" value={procFee} onChange={(e) => setProcFee(e.target.value)} />
            <Input label="Other upfront fees / GST (₹)" inputMode="decimal" value={otherFee} onChange={(e) => setOtherFee(e.target.value)} />
          </div>
          {Boolean(localErr || calc.error) && (
            <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
              {localErr ?? describeError(calc.error)}
            </div>
          )}
          <Button type="submit" variant="primary" loading={calc.pending} className="w-full">
            Reveal true APR &amp; total cost
          </Button>
        </form>
      </Panel>

      <Panel
        eyebrow="Step 2 · True all-inclusive cost"
        title="KFS Verification Result"
        actions={res ? <Badge tone={compareDecimal(res.apr_spread_over_stated_pct, '0') > 0 ? 'warn' : 'ok'}>APR {res.nominal_apr_pct}%</Badge> : undefined}
      >
        {!res ? (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <Calculator className="mb-3 h-8 w-8 text-rose-deep" aria-hidden />
            <p className="font-display text-lg text-wine">See what the loan really costs after upfront deductions</p>
            <p className="mt-1 max-w-md text-sm text-mauve-ink">
              Upfront processing fees reduce the cash you receive in hand while your EMI is still calculated on the full sanctioned principal—pushing up your true APR.
            </p>
          </div>
        ) : (
          <div className="space-y-5">
            {res.hidden_fee_warning && (
              <div role="alert" className="rounded-lg border border-warn/40 bg-warn-bg p-4 text-sm text-ink">
                <div className="flex items-start gap-2.5">
                  <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warn" aria-hidden />
                  <div>
                    <p className="font-semibold text-warn">Upfront-Fee Cost Warning</p>
                    <p className="mt-0.5 leading-relaxed">{res.hidden_fee_warning}</p>
                  </div>
                </div>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <MetricTile label="True All-Inclusive APR" value={`${res.nominal_apr_pct}%`} tone={compareDecimal(res.apr_spread_over_stated_pct, '0') > 0 ? 'warn' : 'ok'} hint={`Quoted rate: ${res.annual_rate_pct}%`} />
              <MetricTile label="Cash You Receive" value={<Money value={res.net_disbursed_amount} />} hint={`After ₹${res.total_upfront_fees} upfront fees`} />
              <MetricTile label="Monthly EMI" value={<Money value={res.exact_emi} />} hint={`Rounded rupee EMI: ₹${res.rounded_emi}`} />
              <MetricTile label="Total Cost of Credit" value={<Money value={res.total_cost_of_credit} />} hint="Total interest + upfront fees" />
            </div>

            <div className="rounded-lg border border-hairline bg-soft/40 p-4 text-sm text-mauve-ink">
              <p className="leading-relaxed text-ink">{res.plain_language_summary}</p>
              <div className="mt-3 grid gap-3 border-t border-hairline pt-3 sm:grid-cols-3">
                <div>
                  <span className="text-xs text-mauve-ink">Total Interest</span>
                  <p className="font-semibold text-ink"><Money value={res.total_interest} /></p>
                </div>
                <div>
                  <span className="text-xs text-mauve-ink">Total Upfront Fees</span>
                  <p className="font-semibold text-ink"><Money value={res.total_upfront_fees} /></p>
                </div>
                <div>
                  <span className="text-xs text-mauve-ink">Monthly IRR (RBI KFS)</span>
                  <p className="font-semibold text-ink">{res.monthly_irr_pct}% / mo</p>
                </div>
              </div>
            </div>
          </div>
        )}
      </Panel>
    </div>
  )
}

function EarlyClosingCalculator() {
  const [outstanding, setOutstanding] = useState('350000.00')
  const [rate, setRate] = useState('9.25')
  const [days, setDays] = useState('14')
  const [floatingIndividual, setFloatingIndividual] = useState('true')
  const [feePct, setFeePct] = useState('4.00')
  const [dayBasis, setDayBasis] = useState<'ACT_365' | 'ACT_360'>('ACT_365')
  const [localErr, setLocalErr] = useState<string | null>(null)

  const [res, setRes] = useState<ForeclosureEstimateResponse | undefined>(undefined)

  const calc = useMutation((signal, body: ForeclosureEstimateRequest) => borrowerApi.foreclosureEstimate(body, { signal }))

  const runCheck = async (e: React.FormEvent) => {
    e.preventDefault()
    setLocalErr(null)
    if (!isDecimalString(outstanding) || compareDecimal(outstanding, '0') <= 0) return setLocalErr('Enter a positive outstanding principal.')
    if (!isDecimalString(rate) || compareDecimal(rate, '0') < 0 || compareDecimal(rate, '100') > 0) return setLocalErr('Enter an interest rate between 0% and 100%.')
    const d = Number(days)
    if (!/^\d+$/.test(days) || d < 0 || d > 366) return setLocalErr('Days since last EMI must be between 0 and 366.')
    if (!isDecimalString(feePct || '0') || compareDecimal(feePct || '0', '0') < 0 || compareDecimal(feePct || '0', '100') > 0) {
      return setLocalErr('Foreclosure fee % must be between 0 and 100.')
    }

    const out = await calc.run({
      outstanding_principal: outstanding.trim(),
      annual_rate_pct: rate.trim(),
      days_since_last_emi: d,
      is_floating_rate_individual: floatingIndividual === 'true',
      stated_foreclosure_fee_pct: (feePct || '0.00').trim(),
      day_count_basis: dayBasis,
    })
    if (out) setRes(out)
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
      <Panel eyebrow="Step 1 · Enter your closing details" title="Early Closing Calculator">
        <form onSubmit={runCheck} className="space-y-4">
          <Input label="Remaining principal balance (₹)" required inputMode="decimal" value={outstanding} onChange={(e) => setOutstanding(e.target.value)} />
          <div className="grid gap-3 sm:grid-cols-2">
            <Input label="Current interest rate (% p.a.)" required inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />
            <Input label="Days since last EMI" required inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} hint="0–366 days" />
          </div>
          <Select
            label="Loan type & borrower category"
            value={floatingIndividual}
            onChange={(e) => setFloatingIndividual(e.target.value)}
            hint="Individual floating-rate non-business term loans qualify for ₹0 RBI foreclosure penalty."
          >
            <option value="true">Floating-rate loan (Individual borrower)</option>
            <option value="false">Fixed-rate or Business / Non-individual loan</option>
          </Select>
          <div className="grid gap-3 sm:grid-cols-2">
            <Input label="Bank's quoted foreclosure fee (%)" inputMode="decimal" value={feePct} onChange={(e) => setFeePct(e.target.value)} />
            <Select label="Interest day-count basis" value={dayBasis} onChange={(e) => setDayBasis(e.target.value as 'ACT_365' | 'ACT_360')}>
              <option value="ACT_365">ACT / 365 (standard)</option>
              <option value="ACT_360">ACT / 360</option>
            </Select>
          </div>
          {Boolean(localErr || calc.error) && (
            <div role="alert" className="rounded-md border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
              {localErr ?? describeError(calc.error)}
            </div>
          )}
          <Button type="submit" variant="primary" loading={calc.pending} className="w-full">
            Calculate legal payoff amount
          </Button>
        </form>
      </Panel>

      <Panel
        eyebrow="Step 2 · Payoff & penalty check"
        title="Early Closing Estimate"
        actions={res ? <Badge tone={res.foreclosure_fee_waived_rbi ? 'ok' : 'warn'}>{res.foreclosure_fee_waived_rbi ? '₹0 RBI Penalty' : 'Fee Applies'}</Badge> : undefined}
      >
        {!res ? (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <ShieldCheck className="mb-3 h-8 w-8 text-rose-deep" aria-hidden />
            <p className="font-display text-lg text-wine">Know your fair payoff figure before requesting a foreclosure letter</p>
            <p className="mt-1 max-w-md text-sm text-mauve-ink">
              Calculates exact daily broken-period interest and checks whether RBI’s zero-foreclosure-fee rule protects your loan from prepayment penalties.
            </p>
          </div>
        ) : (
          <div className="space-y-5">
            <div
              role="status"
              className={`rounded-lg border p-4 text-sm ${
                res.foreclosure_fee_waived_rbi ? 'border-ok/40 bg-ok-bg text-ink' : 'border-info/40 bg-info-bg text-ink'
              }`}
            >
              <div className="flex items-start gap-2.5">
                {res.foreclosure_fee_waived_rbi ? (
                  <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-ok" aria-hidden />
                ) : (
                  <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-info" aria-hidden />
                )}
                <p className="leading-relaxed">{res.rbi_zero_fee_alert}</p>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <MetricTile label="Total Legal Payoff" value={<Money value={res.total_legal_payoff} />} tone="ok" hint="Principal + accrued interest + legal fee" />
              <MetricTile label="Broken-Period Interest" value={<Money value={res.accrued_interest} />} hint={`${res.days_since_last_emi} days (${res.day_count_basis})`} />
              <MetricTile label="Legal Foreclosure Fee" value={<Money value={res.applicable_foreclosure_fee} />} tone={res.foreclosure_fee_waived_rbi ? 'ok' : 'warn'} hint={res.foreclosure_fee_waived_rbi ? 'Waived under RBI rule' : `${res.stated_foreclosure_fee_pct}% quoted`} />
              <MetricTile label="Penalty Savings" value={<Money value={res.potential_fee_savings} />} tone={compareDecimal(res.potential_fee_savings, '0') > 0 ? 'ok' : 'neutral'} hint="Compared to quoted penalty" />
            </div>

            <p className="rounded-lg border border-hairline bg-soft/40 p-4 text-sm leading-relaxed text-ink">
              {res.plain_language_summary}
            </p>
          </div>
        )}
      </Panel>
    </div>
  )
}

function DocumentChecklist() {
  const [category, setCategory] = useState<LoanCategory>('personal')
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const guide = DOCUMENT_GUIDES[category]

  const allItems = guide.sections.flatMap((s) => s.items.map((item) => `${category}::${item}`))
  const doneCount = allItems.filter((k) => checked[k]).length

  return (
    <Panel
      eyebrow="Static Guide · Prepare before applying"
      title="Loan Document Checklist"
      actions={
        <Badge tone={doneCount === allItems.length ? 'ok' : 'neutral'}>
          {doneCount} / {allItems.length} ready
        </Badge>
      }
    >
      <div className="mb-5 flex flex-wrap gap-2" role="tablist" aria-label="Loan type checklist">
        {(Object.keys(DOCUMENT_GUIDES) as LoanCategory[]).map((key) => {
          const active = key === category
          return (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setCategory(key)}
              className={`rounded-lg border px-3.5 py-2 text-sm font-medium transition-colors ${
                active ? 'border-sage bg-sage text-paper font-semibold' : 'border-hairline bg-soft/60 text-mauve-ink hover:text-ink'
              }`}
            >
              {DOCUMENT_GUIDES[key].label}
            </button>
          )
        })}
      </div>

      <p className="mb-4 text-sm text-mauve-ink">{guide.summary}</p>

      <div className="grid gap-4 md:grid-cols-3">
        {guide.sections.map((sec) => (
          <div key={sec.title} className="rounded-lg border border-hairline bg-soft/40 p-4">
            <h3 className="mb-3 flex items-center gap-2 font-display text-base text-wine">
              <FileCheck2 className="h-4 w-4 text-sage" aria-hidden />
              {sec.title}
            </h3>
            <ul className="space-y-2.5">
              {sec.items.map((item) => {
                const key = `${category}::${item}`
                const isDone = !!checked[key]
                return (
                  <li key={key}>
                    <label className="flex cursor-pointer items-start gap-2.5 text-sm leading-snug">
                      <input
                        type="checkbox"
                        checked={isDone}
                        onChange={() => setChecked((prev) => ({ ...prev, [key]: !prev[key] }))}
                        className="mt-1 h-4 w-4 shrink-0 rounded border-hairline accent-sage"
                      />
                      <span className={isDone ? 'text-mauve line-through' : 'text-ink'}>{item}</span>
                    </label>
                  </li>
                )
              })}
            </ul>
          </div>
        ))}
      </div>

      <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-info/35 bg-info-bg p-3.5 text-sm text-ink">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" aria-hidden />
        <p><strong className="text-wine">Borrower tip:</strong> {guide.borrowerTip}</p>
      </div>
    </Panel>
  )
}

export default function BorrowerMode() {
  const [tab, setTab] = useState<BorrowerTab>('cut')

  return (
    <div className="space-y-6">
      <PageHeader
        folio="09"
        title="Borrower Mode"
        lede="Plain-language checks for everyday loan borrowers — verify this month’s bank cut, check hidden fees before borrowing, estimate early payoff, and prepare loan documents."
      />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {TOOLS.map((tool) => {
          const active = tool.id === tab
          return (
            <button
              key={tool.id}
              type="button"
              onClick={() => setTab(tool.id)}
              className={`flex flex-col items-start rounded-xl border p-4 text-left transition-colors ${
                active
                  ? 'border-sage bg-soft shadow-sheet'
                  : 'border-hairline bg-sheet hover:border-rose/60 hover:bg-soft/60'
              }`}
            >
              <div className={`mb-2.5 grid h-9 w-9 place-items-center rounded-lg ${active ? 'bg-sage text-paper' : 'bg-soft text-rose-deep'}`}>
                {tool.icon}
              </div>
              <h2 className="font-display text-base font-semibold text-wine">{tool.title}</h2>
              <p className="mt-1 text-xs leading-relaxed text-mauve-ink">{tool.subtitle}</p>
            </button>
          )
        })}
      </div>

      {tab === 'cut' && <MonthlyCutChecker />}
      {tab === 'kfs' && <KFSChecker />}
      {tab === 'foreclosure' && <EarlyClosingCalculator />}
      {tab === 'docs' && <DocumentChecklist />}
    </div>
  )
}
