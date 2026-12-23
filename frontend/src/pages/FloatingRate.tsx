import { useState } from 'react'
import { PageHeader } from '../components/layout/PageHeader'
import { RequireContract } from '../components/layout/Guards'
import { Tabs } from '../components/common/ui'
import { BenchmarkPanel } from '../components/floating/BenchmarkPanel'
import { DocumentsPanel } from '../components/floating/DocumentsPanel'
import { RateTermsPanel } from '../components/floating/RateTermsPanel'
import { VerificationPanel } from '../components/floating/VerificationPanel'
import { PaymentsPanel } from '../components/floating/PaymentsPanel'
import { HypothesesPanel } from '../components/floating/HypothesesPanel'
import { ImpactPanel, ReportPanel } from '../components/floating/ImpactReportPanel'
import { useAsync } from '../hooks/useAsync'
import { floatingApi } from '../services/api'

type Tab = 'benchmarks' | 'documents' | 'terms' | 'verify' | 'payments' | 'explain' | 'impact' | 'report'
const TABS: Array<{ key: Tab; label: string }> = [
  { key: 'benchmarks', label: '1 · Benchmark history' },
  { key: 'documents', label: '2 · Documents' },
  { key: 'terms', label: '3 · Contract terms' },
  { key: 'verify', label: '4 · Ledger & verification' },
  { key: 'payments', label: '5 · Payments & fees' },
  { key: 'explain', label: '6 · Explanations' },
  { key: 'impact', label: '7 · Financial impact' },
  { key: 'report', label: '8 · Audit report' },
]

function Body({ contractId }: { contractId: string }) {
  const [tab, setTab] = useState<Tab>('benchmarks')
  const [version, setVersion] = useState(0)
  const bump = () => setVersion((v) => v + 1)
  const terms = useAsync((signal) => floatingApi.getTerms(contractId, { signal }), [contractId, version])
  return (
    <div className="space-y-5">
      <Tabs label="Floating-rate verification steps" tabs={TABS} active={tab} onChange={setTab} />
      {tab === 'benchmarks' && <BenchmarkPanel defaultName={terms.data?.benchmark_name} />}
      {tab === 'documents' && <DocumentsPanel contractId={contractId} onApplied={() => { bump(); setTab('terms') }} />}
      {tab === 'terms' && <RateTermsPanel contractId={contractId} onChanged={bump} />}
      {tab === 'verify' && <VerificationPanel contractId={contractId} version={version} onChanged={bump} />}
      {tab === 'payments' && <PaymentsPanel contractId={contractId} version={version} onChanged={bump} />}
      {tab === 'explain' && <HypothesesPanel contractId={contractId} version={version} onChanged={bump} />}
      {tab === 'impact' && <ImpactPanel contractId={contractId} version={version} />}
      {tab === 'report' && <ReportPanel contractId={contractId} onChanged={bump} />}
    </div>
  )
}

export default function FloatingRate() {
  return (
    <>
      <PageHeader
        folio="Floating rate"
        title="Floating-Rate Verification"
        lede="Check a benchmark-linked loan: rebuild what the contract and the benchmark history support, compare it with the lender's interest, test competing explanations, and produce an evidence-backed report. Differences are possibilities to clarify, not accusations."
      />
      <RequireContract>{(id) => <Body contractId={id} />}</RequireContract>
    </>
  )
}
