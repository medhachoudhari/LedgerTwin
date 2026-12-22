import { useId, useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import { getStartedPath, ROUTES } from '../../config/routes'
import Hero3D from './Hero3D'
import { PrimaryButton, SecondaryLink, SectionLink } from './LandingChrome'

const SHOTS = [
  { key: 'dashboard', label: 'Dashboard', file: 'dashboard.png', caption: 'Portfolio overview: contracts, reconciliation runs, outcomes and recent discrepancies — read live from the backend.', alt: 'LedgerTwin dashboard showing contract and reconciliation summary figures, a workflow checklist and a trend chart.' },
  { key: 'shadow-ledger', label: 'Shadow Ledger', file: 'shadow-ledger.png', caption: 'The expected ledger rebuilt from contract terms alone: every instalment split into interest and principal, with run history and a snapshot hash.', alt: 'LedgerTwin Shadow Ledger page listing a run summary and expected ledger events with principal and interest components.' },
  { key: 'reconciliation', label: 'Reconciliation', file: 'reconciliation.png', caption: 'Expected ledger on the left, lender transactions on the right, with match status and confidence for every pairing.', alt: 'LedgerTwin reconciliation workspace pairing expected ledger events with lender statement transactions and match confidence.' },
  { key: 'discrepancies', label: 'Discrepancy Explorer', file: 'discrepancies.png', caption: 'Every variance with its severity, confidence, financial impact and a plain-language explanation. Select one to see its evidence.', alt: 'LedgerTwin discrepancy explorer with severity and category breakdowns and a table of discrepancies.' },
] as const

const SAMPLE_NOTE = 'Screenshots are of the LedgerTwin application running on the repository’s bundled synthetic sample contract and statement — not real lender data.'

function Frame({ shot, eager }: { shot: (typeof SHOTS)[number]; eager?: boolean }) {
  return (
    <figure className="overflow-hidden rounded-lg border border-lp-rule bg-lp-surface shadow-[0_28px_70px_-34px_rgba(0,0,0,0.85)]">
      <div className="flex items-center justify-between gap-3 border-b border-lp-rule px-3.5 py-2 text-xs text-lp-muted">
        <span className="flex items-center gap-1.5" aria-hidden><i className="h-2 w-2 rounded-full bg-lp-rule" /><i className="h-2 w-2 rounded-full bg-lp-rule" /><i className="h-2 w-2 rounded-full bg-lp-rule" /></span>
        <span className="truncate font-medium">LedgerTwin · {shot.label}</span>
        <span className="rounded border border-lp-rule px-2 py-0.5 text-[0.7rem]">Synthetic sample data</span>
      </div>
      <img src={`/landing/${shot.file}`} alt={shot.alt} width={1440} height={900} loading={eager ? 'eager' : 'lazy'} decoding="async" className="block h-auto w-full" />
    </figure>
  )
}

export function Hero() {
  const { status } = useAuth()
  const signedIn = status === 'authenticated'
  return (
    <section aria-labelledby="hero-title" className="relative overflow-hidden bg-lp-bg">
      <div aria-hidden className="pointer-events-none absolute inset-0 opacity-70" style={{ background: 'radial-gradient(54rem 26rem at 78% 30%, rgba(143,185,165,0.09), transparent 60%), radial-gradient(36rem 22rem at 90% 70%, rgba(169,130,150,0.09), transparent 60%)' }} />
      <div className="relative mx-auto grid max-w-[76rem] items-center gap-8 px-5 pb-12 pt-8 sm:px-8 sm:pt-11 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] xl:gap-10 xl:pb-16 xl:pt-12">
        <div>
          <p className="lp-kicker">Independent loan-ledger reconstruction</p>
          <h1 id="hero-title" className="lp-h1 mt-3.5 text-balance">Every Loan Has Two Sides. <span className="text-lp-btn">Make Sure They Agree.</span></h1>
          <p className="lp-lede mt-4 max-w-[33rem] text-lp-muted">
            LedgerTwin independently reconstructs expected loan activity and reconciles it against lender transaction records, helping financial teams identify discrepancies with transparent evidence.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            {signedIn ? (
              <PrimaryButton to={ROUTES.app} size="lg">Open dashboard</PrimaryButton>
            ) : (
              <>
                <PrimaryButton to={getStartedPath()} size="lg">Get Started</PrimaryButton>
                <SecondaryLink to={ROUTES.signIn} size="lg">Sign In</SecondaryLink>
              </>
            )}
          </div>
          <p className="mt-4"><SectionLink id="how-it-works" className="text-[0.94rem] text-lp-muted underline decoration-lp-rule underline-offset-4 transition-colors hover:text-lp-fg">See how it works ↓</SectionLink></p>
        </div>
        <Hero3D />
      </div>
    </section>
  )
}

const PROBLEMS = [
  ['Missing payments', 'An instalment fell due, but no matching payment appears in the lender’s statement.'],
  ['Duplicate transactions', 'The same payment posted twice. The extra amount should be held aside, not quietly applied.'],
  ['Partial payments', 'A payment arrived, but for less than the amount the contract required.'],
  ['Unexpected fees', 'A charge was posted that nothing in the contract authorises.'],
  ['Interest differences', 'The interest charged differs from the interest the stated calculation policy produces.'],
  ['Reversals and refunds', 'Money moves back and forth, and a reversal may not clearly link to the payment it undoes.'],
  ['Outstanding balance mismatches', 'After everything is applied, the principal rebuilt from actual activity is not the principal the contract implies.'],
] as const

export function Problem() {
  return (
    <section aria-labelledby="problem-title" className="border-t border-lp-rule bg-lp-band">
      <div className="mx-auto grid max-w-[76rem] gap-10 px-5 py-14 sm:px-8 sm:py-16 lg:grid-cols-[minmax(0,5fr)_minmax(0,6.5fr)] lg:gap-14 lg:py-20">
        <div className="lg:sticky lg:top-20 lg:self-start">
          <p className="lp-kicker">The problem</p>
          <h2 id="problem-title" className="lp-h2 mt-3 text-balance">A recorded balance isn’t the same as a verified balance.</h2>
          <p className="lp-lede mt-5 text-lp-muted">
            A statement is the lender’s own account of what happened. Checking it against itself can only show that it is internally consistent.
          </p>
          <p className="mt-3.5 text-[0.95rem] leading-relaxed text-lp-muted">
            Independent verification starts from the contract. LedgerTwin works out what should have happened before it looks at the statement, so every difference is a finding rather than an assumption — traceable to a rule, a source row and a balance.
          </p>
        </div>
        <ol className="border-t border-lp-fg/60">
          {PROBLEMS.map(([t, d], i) => (
            <li key={t} className="grid grid-cols-[2.5rem_1fr] gap-3 border-b border-lp-rule py-3.5 sm:grid-cols-[3rem_1fr]">
              <span className="num text-xl font-bold text-lp-accent">{String(i + 1).padStart(2, '0')}</span>
              <div>
                <h3 className="text-[1.08rem] font-bold leading-snug text-lp-fg">{t}</h3>
                <p className="mt-1 text-[0.92rem] leading-relaxed text-lp-muted">{d}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}

const STAGES = [
  ['01', 'Loan Contract', 'Capture the original contractual terms.', 'Principal, rate, tenure, dates, fees and an explicit calculation policy — with no silent defaults.', 'Expected side'],
  ['02', 'Shadow Ledger', 'Independently reconstruct expected loan activity.', 'Disbursement, each instalment split into interest and principal, and contractual fees — built without looking at the statement.', 'Expected side'],
  ['03', 'Transaction Import', 'Bring in the lender’s actual records.', 'CSV statements are validated row by row, protected against duplicates, and every transaction keeps its source file and row number.', 'Actual side'],
  ['04', 'Reconciliation', 'Compare expected activity against actual transactions.', 'Postings are matched with a stated confidence, and the running balance is rebuilt from what actually posted.', 'Expected meets actual'],
  ['05', 'Explainable Audit Report', 'Identify discrepancies and preserve the evidence.', 'Each variance carries an explanation, its source and balance point. Reviewer decisions are appended and never edited.', 'Explained & recorded'],
] as const

export function HowItWorks() {
  return (
    <section id="how-it-works" tabIndex={-1} aria-labelledby="how-title" className="scroll-mt-16 border-t border-lp-rule bg-lp-bg outline-none">
      <div className="mx-auto max-w-[76rem] px-5 py-14 sm:px-8 sm:py-16 lg:py-20">
        <p className="lp-kicker">How LedgerTwin works</p>
        <h2 id="how-title" className="lp-h2 mt-3 max-w-[24ch] text-balance">Rebuild the expectation first. Then compare.</h2>

        <div className="relative mt-10">
          {/* The rail: the expected line runs through stages 1–2; the lender's actual records join it at stage 3. */}
          <div className="absolute left-0 right-0 top-[1.25rem] hidden h-px bg-lp-accent/70 lg:block" aria-hidden />
          <div className="absolute left-[40%] right-0 top-[calc(1.25rem+5px)] hidden h-px bg-lp-btn/80 lg:block" aria-hidden />
          <ol className="relative grid gap-4 md:grid-cols-2 lg:grid-cols-5 lg:gap-4">
            {STAGES.map(([n, t, lead, detail, side]) => (
              <li key={n} className="flex flex-col">
                <span className="relative z-10 grid h-10 w-10 place-items-center rounded-full border border-lp-rule bg-lp-surface text-base font-bold text-lp-fg num">{n}</span>
                <div className="mt-4 flex-1 rounded-lg border border-lp-rule bg-lp-surface/65 p-4">
                  <p className="lp-kicker">{side}</p>
                  <h3 className="mt-2 text-[1.08rem] font-bold leading-snug text-lp-fg">{t}</h3>
                  <p className="mt-1.5 text-[0.92rem] font-semibold leading-snug text-lp-fg/95">{lead}</p>
                  <p className="mt-2 text-[0.86rem] leading-relaxed text-lp-muted">{detail}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  )
}

const CAPS = [
  ['Independent Shadow Ledger reconstruction', 'Expected disbursement, scheduled EMI and contractual fee events are generated from contract terms and policy alone, then saved as immutable, hash-stamped runs so earlier results are never overwritten.'],
  ['Deterministic financial calculations', 'All money is handled as exact decimals under an explicit calculation policy. The supported product is the fixed-rate monthly amortising loan; conventions that aren’t implemented are rejected rather than approximated.'],
  ['Transaction matching', 'Posted transactions are matched to expected events with graded confidence, within configurable amount, date and grace tolerances. Reversals, refunds and suspected duplicates are paired or flagged explicitly.'],
  ['Dynamic running-balance reconstruction', 'The loan is replayed event by event. Principal, interest due, fees, unapplied credit and advance reserves are tracked separately, so an overpayment never silently reduces principal.'],
  ['Explainable discrepancy classification', 'Fourteen categories, each with severity, confidence, financial impact and a neutral plain-language explanation. LedgerTwin flags variances for review; it never labels anything as fraud.'],
  ['Evidence-backed audit reporting and calculation lineage', 'Reports carry the policy snapshot, source file and row, balance point and full run history. Reviewer decisions are recorded append-only alongside an audit trail.'],
] as const

export function Capabilities() {
  return (
    <section id="capabilities" tabIndex={-1} aria-labelledby="cap-title" className="scroll-mt-16 border-t border-lp-rule bg-lp-band outline-none">
      <div className="mx-auto max-w-[76rem] px-5 py-14 sm:px-8 sm:py-16 lg:py-20">
        <div className="grid gap-4 lg:grid-cols-[5fr_6fr] lg:items-end lg:gap-12">
          <div>
            <p className="lp-kicker">Core capabilities</p>
            <h2 id="cap-title" className="lp-h2 mt-3 text-balance">What the system does today.</h2>
          </div>
          <p className="lp-lede text-lp-muted">Each capability below is implemented in the current backend and available through the application.</p>
        </div>
        <ul className="mt-9 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {CAPS.map(([t, d], i) => (
            <li key={t} className="rounded-lg border border-lp-rule bg-lp-surface/75 p-5">
              <span className="num text-xs font-bold tracking-[0.14em] text-lp-accent">{String(i + 1).padStart(2, '0')}</span>
              <h3 className="mt-2 text-[1.1rem] font-bold leading-snug text-lp-fg">{t}</h3>
              <p className="mt-2 text-[0.9rem] leading-relaxed text-lp-muted">{d}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

export function ProductPreview() {
  const [active, setActive] = useState<(typeof SHOTS)[number]['key']>('dashboard')
  const id = useId()
  const shot = SHOTS.find((s) => s.key === active)!
  const onKey = (e: React.KeyboardEvent, i: number) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
    e.preventDefault()
    const n = (i + (e.key === 'ArrowRight' ? 1 : -1) + SHOTS.length) % SHOTS.length
    setActive(SHOTS[n]!.key)
    document.getElementById(`${id}-tab-${SHOTS[n]!.key}`)?.focus()
  }
  return (
    <section id="product" tabIndex={-1} aria-labelledby="product-title" className="scroll-mt-16 border-t border-lp-rule bg-lp-band outline-none">
      <div className="mx-auto max-w-[76rem] px-5 py-14 sm:px-8 sm:py-16 lg:py-20">
        <div className="grid gap-4 lg:grid-cols-[5fr_6fr] lg:items-end lg:gap-12">
          <div>
            <p className="lp-kicker">The product</p>
            <h2 id="product-title" className="lp-h2 mt-3 max-w-[22ch] text-balance">See the work, not a mock-up.</h2>
          </div>
          <p className="lp-lede text-lp-muted">Four views from the running application.</p>
        </div>

        <div role="tablist" aria-label="Application views" className="mt-7 flex gap-1 overflow-x-auto border-b border-lp-rule">
          {SHOTS.map((s, i) => {
            const on = s.key === active
            return (
              <button
                key={s.key}
                id={`${id}-tab-${s.key}`}
                role="tab"
                aria-selected={on}
                aria-controls={`${id}-panel`}
                tabIndex={on ? 0 : -1}
                onKeyDown={(e) => onKey(e, i)}
                onClick={() => setActive(s.key)}
                className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2.5 text-[0.94rem] font-medium transition-colors ${on ? 'border-lp-accent text-lp-fg' : 'border-transparent text-lp-muted hover:text-lp-fg'}`}
              >
                {s.label}
              </button>
            )
          })}
        </div>
        <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-tab-${active}`} className="mt-6 max-w-[60rem]">
          <Frame shot={shot} />
          <p className="mt-4 max-w-3xl text-[0.95rem] text-lp-fg">{shot.caption}</p>
          <p className="mt-1.5 max-w-3xl text-xs text-lp-muted">{SAMPLE_NOTE}</p>
        </div>
      </div>
    </section>
  )
}

const AUDIENCES = [
  ['Banks', 'Give lending operations an independent second opinion on loan ledgers, built from the contract rather than from the system being checked.'],
  ['NBFCs', 'Check statements and balances across a loan book against contractual terms, with each difference traced to its cause.'],
  ['FinTech lenders', 'Verify that automated lending platforms apply the contract as written — payments, fees, interest and reversals included.'],
  ['Financial auditors', 'Work from reproducible, evidence-linked findings: the policy used, the source row, the balance point and every earlier run.'],
  ['Internal finance and compliance teams', 'Review variances in one place and record dispositions in an append-only trail that can’t be rewritten later.'],
] as const

export function About() {
  return (
    <section id="about" tabIndex={-1} aria-labelledby="about-title" className="scroll-mt-16 border-t border-lp-rule bg-lp-bg outline-none">
      <div className="mx-auto max-w-[76rem] px-5 py-14 sm:px-8 sm:py-16 lg:py-20">
        <div className="grid gap-4 lg:grid-cols-[5fr_6fr] lg:items-end lg:gap-12">
          <div>
            <p className="lp-kicker">About · Who uses LedgerTwin</p>
            <h2 id="about-title" className="lp-h2 mt-3 text-balance">Built for the people who have to be sure.</h2>
          </div>
          <p className="lp-lede text-lp-muted">
            LedgerTwin is designed for teams that need to show — not just assert — that a loan ledger matches its contract.
          </p>
        </div>
        <dl className="mt-9 border-t border-lp-fg/60">
          {AUDIENCES.map(([t, d]) => (
            <div key={t} className="grid gap-1.5 border-b border-lp-rule py-4 lg:grid-cols-[4.5fr_6.5fr] lg:items-baseline lg:gap-10">
              <dt className="text-[1.1rem] font-bold text-lp-fg">{t}</dt>
              <dd className="text-[0.92rem] leading-relaxed text-lp-muted">{d}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-8 max-w-3xl rounded-r-lg border-l-2 border-lp-accent bg-lp-surface/50 px-5 py-3.5">
          <p className="text-[0.92rem] leading-relaxed text-lp-fg">
            <span className="font-bold">What LedgerTwin is, and isn’t.</span> It is an independent verification prototype. It does not replace a loan management system, does not detect fraud, and does not issue a statutory audit opinion or a compliance certification. Its findings are analytical variances for people to review.
          </p>
        </div>
      </div>
    </section>
  )
}

export function FinalCta() {
  const { status } = useAuth()
  const signedIn = status === 'authenticated'
  return (
    <section aria-labelledby="cta-title" className="border-t border-lp-rule bg-lp-inverse text-lp-inverse-fg">
      <div className="mx-auto max-w-[76rem] px-5 py-14 sm:px-8 sm:py-16 lg:py-20">
        <h2 id="cta-title" className="lp-cta-h2 max-w-[22ch] text-balance">Verify the numbers. Understand the differences.</h2>
        <p className="mt-4 max-w-xl text-[1rem] leading-relaxed text-lp-inverse-muted">Start with a contract, rebuild the expected ledger and see exactly where the lender’s records differ.</p>
        <div className="mt-6 flex flex-wrap gap-3">
          {signedIn ? (
            <PrimaryButton to={ROUTES.app} size="lg">Open dashboard</PrimaryButton>
          ) : (
            <>
              <PrimaryButton to={getStartedPath()} size="lg">Get Started</PrimaryButton>
              <SecondaryLink to={ROUTES.signIn} size="lg">Sign In</SecondaryLink>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
