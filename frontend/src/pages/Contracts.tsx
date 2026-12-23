import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FolderOpen, Plus, Search } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Button, EmptyState, Input, Panel, SkeletonRows } from '../components/common/ui'
import { DataTable } from '../components/common/DataTable'
import { Modal } from '../components/common/Overlays'
import { Money } from '../components/common/Money'
import { ContractForm } from '../components/contracts/ContractForm'
import { useWorkspace } from '../context/WorkspaceContext'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useMutation } from '../hooks/useMutation'
import { describeError } from '../services/http'
import { compareDecimal } from '../utils/decimal'
import { formatDate, formatRate, humanize } from '../utils/format'

export default function Contracts() {
  const { contracts, contractsLoading, activeContractId, setActiveContractId, registerContract, openContractById, missingIds, forgetContract } = useWorkspace()
  const toast = useToast()
  const nav = useNavigate()
  const { canWrite } = useAuth()
  const [creating, setCreating] = useState(false)
  const [lookupId, setLookupId] = useState('')
  const lookup = useMutation((_s, id: string) => openContractById(id))

  const open = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!lookupId.trim()) return
    const c = await lookup.run(lookupId)
    if (c) {
      toast.success('Contract opened', c.contract_id)
      setLookupId('')
    }
  }

  return (
    <>
      <PageHeader
        folio="02"
        title="Loan Contracts"
        lede="The contractual source of truth. LedgerTwin reconstructs the expected ledger from these terms alone — never from the lender’s statement."
        actions={
          <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)} disabled={!canWrite} title={canWrite ? undefined : 'Your role is read-only'}>
            New contract
          </Button>
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Panel eyebrow="Registered in this browser" title="Contracts" bodyClassName="!px-4 sm:!px-5">
          {contractsLoading && contracts.length === 0 ? (
            <SkeletonRows rows={4} />
          ) : (
            <DataTable
              caption="Loan contracts"
              rows={contracts}
              rowKey={(c) => c.contract_id}
              onRowClick={(c) => nav(`/contracts/${encodeURIComponent(c.contract_id)}`)}
              selectedKey={activeContractId}
              initialSort={{ key: 'created', dir: 'desc' }}
              emptyTitle="No contracts yet"
              emptyBody="Register a new loan contract, or open an existing one by its contract ID."
              columns={[
                { key: 'id', header: 'Contract', compare: (a, b) => a.contract_id.localeCompare(b.contract_id), render: (c) => (
                  <div>
                    <span className="mono-id font-medium text-wine">{c.contract_id}</span>
                    {c.contract_id === activeContractId && <span className="ml-2 text-[0.78rem] font-semibold uppercase tracking-wider text-rose-deep">working</span>}
                  </div>
                ) },
                { key: 'principal', header: 'Principal', align: 'right', compare: (a, b) => compareDecimal(a.principal_amount, b.principal_amount), render: (c) => <Money value={c.principal_amount} currency={c.currency} /> },
                { key: 'rate', header: 'Rate', align: 'right', compare: (a, b) => compareDecimal(a.annual_interest_rate, b.annual_interest_rate), render: (c) => <span className="num">{formatRate(c.annual_interest_rate)}</span> },
                { key: 'tenure', header: 'Tenure', align: 'right', hideBelow: 'sm', compare: (a, b) => a.tenure_months - b.tenure_months, render: (c) => <span className="num">{c.tenure_months} mo</span> },
                { key: 'disb', header: 'Disbursed', hideBelow: 'md', compare: (a, b) => a.disbursement_date.localeCompare(b.disbursement_date), render: (c) => formatDate(c.disbursement_date) },
                { key: 'fees', header: 'Fees', align: 'right', hideBelow: 'lg', render: (c) => <span className="num">{c.applicable_fees.length}</span> },
                { key: 'policy', header: 'Policy', hideBelow: 'lg', render: (c) => <span className="text-xs">{humanize(c.calculation_policy.day_count_convention)} · v{c.calculation_policy.policy_version}</span> },
                { key: 'created', header: 'Registered', hideBelow: 'lg', compare: (a, b) => a.created_at.localeCompare(b.created_at), render: (c) => <span className="text-xs text-mauve-ink">{formatDate(c.created_at)}</span> },
                { key: 'act', header: '', align: 'right', render: (c) => (
                  c.contract_id === activeContractId ? null : (
                    <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); setActiveContractId(c.contract_id) }}>Use</Button>
                  )
                ) },
              ]}
            />
          )}
          {missingIds.length > 0 && (
            <div className="mt-4 rounded-md border border-warn/30 bg-warn-bg px-3 py-2 text-xs text-warn">
              {missingIds.length} remembered contract{missingIds.length > 1 ? 's were' : ' was'} not found on the backend (database reset?):{' '}
              {missingIds.map((id) => (
                <button key={id} className="mono-id mr-2 underline" onClick={() => forgetContract(id)} title="Forget this ID">{id} ✕</button>
              ))}
            </div>
          )}
        </Panel>

        <aside className="space-y-6">
          <Panel eyebrow="Existing contract" title="Open by ID">
            <form onSubmit={open} className="space-y-3">
              <Input label="Contract ID" value={lookupId} onChange={(e) => setLookupId(e.target.value)} placeholder="SYNTH-FIXED-INR-500K-36M" error={lookup.error ? describeError(lookup.error) : undefined} />
              <Button type="submit" variant="secondary" icon={<Search className="h-4 w-4" />} loading={lookup.pending} className="w-full">
                Look up on backend
              </Button>
            </form>
            <p className="mt-3 text-xs leading-relaxed text-mauve-ink">
              The API has no endpoint that lists every contract, so LedgerTwin remembers the contracts you create or open here (in this browser only) and re-fetches each from the backend.
            </p>
          </Panel>
          {contracts.length === 0 && !contractsLoading && (
            <Panel>
              <EmptyState icon={<FolderOpen className="h-5 w-5" />} title="Start with a contract" body="A sample synthetic contract can be prefilled in the creation form." />
            </Panel>
          )}
        </aside>
      </div>

      <Modal open={creating} onClose={() => setCreating(false)} title="Register a loan contract" width="max-w-3xl">
        <ContractForm
          onCancel={() => setCreating(false)}
          onOpenExisting={async (id) => {
            const c = await openContractById(id)
            setCreating(false)
            toast.success('Contract opened', c.contract_id)
            nav(`/contracts/${encodeURIComponent(c.contract_id)}`)
          }}
          onCreated={(c) => {
            registerContract(c)
            setCreating(false)
            toast.success('Contract registered', c.contract_id)
            nav(`/contracts/${encodeURIComponent(c.contract_id)}`)
          }}
        />
      </Modal>
    </>
  )
}
