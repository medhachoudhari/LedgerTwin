import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, FileArchive, Trash2 } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Button, ErrorState, SkeletonRows } from '../components/common/ui'
import { ContractTerms, FeesPanel, PolicyPanel } from '../components/contracts/ContractSummary'
import { useAsync } from '../hooks/useAsync'
import { useMutation } from '../hooks/useMutation'
import { api, evidencePackApi } from '../services/api'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAuth } from '../context/AuthContext'
import { useConfirm } from '../components/common/Overlays'
import { useToast } from '../context/ToastContext'

export default function ContractDetail() {
  const { contractId = '' } = useParams()
  const { setActiveContractId, activeContractId, forgetContract } = useWorkspace()
  const { canWrite } = useAuth()
  const confirm = useConfirm()
  const toast = useToast()
  const nav = useNavigate()
  const { data, error, loading, reload } = useAsync((s) => api.getContract(contractId, { signal: s }), [contractId])
  const packMut = useMutation((signal) => evidencePackApi.download(contractId, { signal }))
  const downloadPack = async () => {
    const ok = await packMut.run()
    if (ok) toast.success('Evidence Pack downloaded', `${contractId}_evidence_pack.zip`)
  }

  const forget = async () => {
    const ok = await confirm({
      title: 'Remove from this browser?',
      body: 'This only removes the contract from your local list. The contract and its records remain on the backend and can be reopened by ID.',
      confirmLabel: 'Remove from list',
      tone: 'danger',
    })
    if (ok) {
      forgetContract(contractId)
      toast.success('Removed from local list', contractId)
      nav('/contracts')
    }
  }

  return (
    <>
      <PageHeader
        folio="02"
        title={contractId}
        lede="Contract record as persisted by the backend, including the immutable calculation-policy snapshot bound to it."
        actions={
          <>
            <Link to="/contracts"><Button variant="ghost" icon={<ArrowLeft className="h-4 w-4" />}>All contracts</Button></Link>
            {data && <Button variant="secondary" icon={<FileArchive className="h-4 w-4" />} loading={packMut.pending} disabled={!canWrite} onClick={downloadPack}>Download Evidence Pack (ZIP)</Button>}
            {activeContractId !== contractId && data && <Button onClick={() => setActiveContractId(contractId)}>Set as working contract</Button>}
            <Button variant="ghost" icon={<Trash2 className="h-4 w-4" />} onClick={forget}>Remove</Button>
          </>
        }
      />
      {loading && <SkeletonRows rows={6} />}
      {error != null && <ErrorState error={error} onRetry={reload} />}
      {data && (
        <div className="space-y-6">
          <ContractTerms c={data} />
          <div className="grid gap-6 xl:grid-cols-2">
            <PolicyPanel c={data} />
            <FeesPanel c={data} />
          </div>
          <div className="flex flex-wrap gap-2">
            {([
              ['/import', 'Import lender statement'],
              ['/shadow-ledger', 'Generate Shadow Ledger'],
              ['/reconciliation', 'Start a reconciliation'],
              ['/floating-rate', 'Floating-rate verification'],
            ] as const).map(([to, label]) => (
              <Link key={to} to={to} onClick={() => setActiveContractId(contractId)}>
                <Button variant="secondary" icon={<ArrowRight className="h-4 w-4" />}>{label}</Button>
              </Link>
            ))}
          </div>
        </div>
      )}
    </>
  )
}
