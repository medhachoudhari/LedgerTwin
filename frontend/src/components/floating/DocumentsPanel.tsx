import { useEffect, useState } from 'react'
import { AlertTriangle, Check, FileText, Upload, X } from 'lucide-react'
import { Badge, Button, Input, Panel, Select, SkeletonRows } from '../common/ui'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { describeError, downloadFile } from '../../services/http'
import { formatBytes, formatDateTime, humanize } from '../../utils/format'
import { TERM_LABELS, type TermKey } from '../../utils/floating'
import type { DocType, DocumentDetail, Proposal } from '../../types/floating'
import { Caveat } from './shared'

const TYPES: Array<{ v: DocType; l: string }> = [
  { v: 'LOAN_AGREEMENT', l: 'Loan agreement' }, { v: 'SANCTION_LETTER', l: 'Sanction letter' }, { v: 'KEY_FACT_STATEMENT', l: 'Key Fact Statement' },
  { v: 'RESET_NOTICE', l: 'Reset / rate-change notice (stored, not parsed)' }, { v: 'OTHER', l: 'Other (stored, not parsed)' },
]

function SourceView({ docId, p }: { docId: string; p: Proposal }) {
  const txt = useAsync((signal) => floatingApi.documentText(docId, { signal }), [docId])
  if (txt.loading) return <SkeletonRows rows={2} />
  const page = txt.data?.pages.find((x) => x.page === p.page)?.text
  if (page == null) return <p className="text-sm text-crit">Source page unavailable.</p>
  const a = Math.max(0, p.char_start - 400), b = Math.min(page.length, p.char_end + 400)
  return (
    <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded border border-hairline bg-soft p-3 text-xs leading-relaxed">
      {a > 0 && '…'}{page.slice(a, p.char_start)}<mark className="bg-warn/30 text-ink">{page.slice(p.char_start, p.char_end)}</mark>{page.slice(p.char_end, b)}{b < page.length && '…'}
    </pre>
  )
}

function ProposalCard({ docId, p, onDecided, canWrite }: { docId: string; p: Proposal; onDecided: () => void; canWrite: boolean }) {
  const [value, setValue] = useState(p.user_value ?? p.value)
  const [source, setSource] = useState(false)
  const decide = useMutation((signal, action: 'ACCEPT' | 'REJECT') =>
    floatingApi.decide(p.extraction_id, action === 'ACCEPT' ? { action, value } : { action }, { signal }))
  const run = async (a: 'ACCEPT' | 'REJECT') => { if (await decide.run(a)) onDecided() }
  const tone = p.decision === 'ACCEPTED' ? 'ok' : p.decision === 'REJECTED' ? 'neutral' : 'warn'
  return (
    <li className="rounded border border-hairline p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-wine">{p.label}</span>
        <Badge tone={tone}>{humanize(p.decision)}</Badge>
        {p.review_status === 'REVIEW_REQUIRED' && <Badge tone="warn">Review Required</Badge>}
        {!p.applies_to_rate_terms && <Badge tone="neutral">For reference</Badge>}
        {p.conflicts_with_other_values && <Badge tone="crit">Other values found for this term</Badge>}
        {p.matches_contract_record === true && <Badge tone="ok">Matches contract record</Badge>}
        {p.matches_contract_record === false && <Badge tone="crit">Differs from contract record</Badge>}
      </div>
      <p className="mt-2 text-sm">Proposed value: <span className="num font-semibold">{p.user_value ?? p.value}</span>{p.user_value && <span className="text-mauve-ink"> (corrected from {p.value})</span>}</p>
      <blockquote className="mt-2 border-l-4 border-hairline pl-3 text-sm italic text-mauve-ink">“{p.quote}”</blockquote>
      <p className="mt-1 text-xs text-mauve-ink">Page {p.page}{p.clause ? ` · clause ${p.clause}` : ' · no clause number found'}</p>
      {p.note && <p className="mt-1 text-xs text-warn">{p.note}</p>}
      <button type="button" className="mt-2 text-xs text-wine underline" onClick={() => setSource((s) => !s)}>{source ? 'Hide source text' : 'Show source text'}</button>
      {source && <div className="mt-2"><SourceView docId={docId} p={p} /></div>}
      {canWrite ? (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <Input label="Value to use (edit if the document differs)" value={value} onChange={(e) => setValue(e.target.value)} className="min-w-64" />
          <Button variant="primary" size="sm" icon={<Check className="h-4 w-4" />} loading={decide.pending} onClick={() => run('ACCEPT')}>Accept</Button>
          <Button variant="secondary" size="sm" icon={<X className="h-4 w-4" />} onClick={() => run('REJECT')}>Reject</Button>
        </div>
      ) : null}
      {decide.error != null && <p role="alert" className="mt-2 text-sm text-crit">{describeError(decide.error)}</p>}
    </li>
  )
}

export function DocumentsPanel({ contractId, onApplied }: { contractId: string; onApplied: () => void }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const [docType, setDocType] = useState<DocType>('SANCTION_LETTER')
  const [file, setFile] = useState<File | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const list = useAsync((signal) => floatingApi.listDocuments(contractId, { signal }), [contractId])
  const detail = useAsync((signal) => floatingApi.getDocument(open as string, { signal }), [open], !!open)
  useEffect(() => { setOpen(null) }, [contractId])

  const upload = useMutation((signal, f: File) => floatingApi.uploadDocument(contractId, f, docType, { signal }))
  const apply = useMutation((signal) => floatingApi.applyDocuments(contractId, { signal }))
  const onUpload = async () => {
    if (!file) return
    const d = await upload.run(file)
    if (d) { setFile(null); list.reload(); detail.setData(d as DocumentDetail); setOpen(d.document_id); toast.success('Document stored', `${d.proposed_terms} term(s) proposed for review`) }
  }
  const onApply = async () => {
    const r = await apply.run()
    if (r) { toast.success('Draft terms created', `${r.applied_from_documents.length} term(s) from your accepted proposals. Review and confirm them next.`); onApplied() }
  }
  const dl = (d: { document_id: string; filename: string }) => downloadFile(floatingApi.documentFilePath(d.document_id), d.filename).catch(() => undefined)
  const groups = (detail.data?.proposals ?? []).reduce<Record<string, Proposal[]>>((m, p) => ((m[p.term] ??= []).push(p), m), {})

  return (
    <div className="space-y-5">
      <Panel title="Contract documents" eyebrow="Step 2">
        <div className="space-y-4">
          <Caveat>
            Upload the loan agreement, sanction letter or Key Fact Statement (text-layer or scanned PDF, or .txt). LedgerTwin runs a two-stage reader
            (text-layer fast path with OCR fallback for scanned PDFs) and shows the exact quote, page and clause for each proposed term.{' '}
            <strong>Nothing is used until you accept it.</strong> Documents are stored in the database without encryption and cannot be deleted from the app.
          </Caveat>
          <div className="flex flex-wrap items-end gap-3">
            <Select label="Document type" value={docType} onChange={(e) => setDocType(e.target.value as DocType)}>
              {TYPES.map((t) => <option key={t.v} value={t.v}>{t.l}</option>)}
            </Select>
            <label className="text-sm"><span className="eyebrow block">File (max 10 MB)</span>
              <input type="file" accept=".pdf,.txt,application/pdf,text/plain" disabled={!canWrite} onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="mt-1 text-sm" />
            </label>
            <Button variant="primary" icon={<Upload className="h-4 w-4" />} loading={upload.pending} disabled={!file || !canWrite} onClick={onUpload}>Upload</Button>
          </div>
          {upload.error != null && <p role="alert" className="text-sm text-crit">{describeError(upload.error)}</p>}
          {list.loading ? <SkeletonRows rows={2} /> : (list.data?.documents.length ?? 0) === 0 ? <p className="text-sm text-mauve-ink">No documents uploaded yet.</p> : (
            <ul className="divide-y divide-hairline rounded border border-hairline">
              {list.data!.documents.map((d) => (
                <li key={d.document_id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                  <div className="min-w-0"><FileText className="mr-1 inline h-4 w-4" /><span className="font-medium">{d.filename}</span>{' '}
                    <Badge tone="neutral">{humanize(d.doc_type)}</Badge>{' '}
                    {d.extraction_method === 'ocr' ? (
                      <Badge tone="warn">OCR (Review Required){d.ocr_confidence ? ` · ${d.ocr_confidence}%` : ''}</Badge>
                    ) : d.text_status === 'TEXT_EXTRACTED' ? (
                      <Badge tone="ok">Text Layer</Badge>
                    ) : (
                      <Badge tone="crit">No Text Layer</Badge>
                    )}
                    <p className="text-xs text-mauve-ink">{d.page_count} page(s) · {formatBytes(d.size_bytes)} · {formatDateTime(d.uploaded_at)} · {d.parsing}</p>
                  </div>
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" onClick={() => setOpen(d.document_id)}>Review proposals ({d.proposed_terms})</Button>
                    <Button size="sm" variant="secondary" onClick={() => dl(d)}>Original</Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Panel>

      {open && (
        <Panel title={detail.data ? `Proposed terms: ${detail.data.filename}` : 'Proposed terms'} eyebrow="Review"
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {detail.data && (
                detail.data.extraction_method === 'ocr' ? (
                  <Badge tone="warn">OCR (Review Required){detail.data.ocr_confidence ? ` · ${detail.data.ocr_confidence}%` : ''}</Badge>
                ) : detail.data.text_status === 'TEXT_EXTRACTED' ? (
                  <Badge tone="ok">Text Layer</Badge>
                ) : (
                  <Badge tone="crit">No Text Layer</Badge>
                )
              )}
              <Button variant="primary" loading={apply.pending} disabled={!canWrite} onClick={onApply}>Create draft terms from accepted</Button>
            </div>
          }>
          {detail.loading ? <SkeletonRows rows={4} /> : detail.error != null ? <p className="text-sm text-crit">{describeError(detail.error)}</p> : detail.data && (
            <div className="space-y-4">
              {detail.data.extraction_method === 'ocr' && (
                <div role="alert" className="flex items-start gap-2.5 rounded-lg border border-warn/40 bg-warn-bg p-3.5 text-sm text-ink">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-hidden />
                  <p>
                    <strong>OCR Fallback Applied:</strong> This scanned PDF was read via OCR
                    {detail.data.ocr_confidence ? ` (mean confidence ${detail.data.ocr_confidence}%)` : ''}.
                    Please verify every extracted number, date, and spread against the original scanned document before saving.
                  </p>
                </div>
              )}
              <p className="text-sm text-mauve-ink">{detail.data.disclaimer}</p>
              {apply.error != null && <p role="alert" className="text-sm text-crit">{describeError(apply.error)}</p>}
              {detail.data.proposals.length === 0 && <p className="text-sm">{detail.data.parsing}</p>}
              {Object.entries(groups).map(([term, ps]) => (
                <section key={term}>
                  <h3 className="eyebrow mb-2">{TERM_LABELS[term as TermKey] ?? humanize(term)}</h3>
                  <ul className="space-y-3">{ps.map((p) => <ProposalCard key={p.extraction_id} docId={detail.data!.document_id} p={p} canWrite={canWrite} onDecided={detail.reload} />)}</ul>
                </section>
              ))}
              {detail.data.not_found_in_this_document.length > 0 && (
                <p className="text-sm text-mauve-ink">Not found in this document (enter manually if the contract states it):{' '}
                  {detail.data.not_found_in_this_document.map((t) => TERM_LABELS[t as TermKey] ?? humanize(t)).join(', ')}.</p>
              )}
            </div>
          )}
        </Panel>
      )}
    </div>
  )
}
