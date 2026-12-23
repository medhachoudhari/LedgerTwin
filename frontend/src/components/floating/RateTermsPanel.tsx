import { useEffect, useState } from 'react'
import { CheckCircle2, Save } from 'lucide-react'
import { Badge, Button, Input, Panel, Select, SkeletonRows } from '../common/ui'
import { useAsync } from '../../hooks/useAsync'
import { useMutation } from '../../hooks/useMutation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { floatingApi } from '../../services/api'
import { ApiError, describeError } from '../../services/http'
import { emptyForm, formFromTerms, TERM_LABELS, termsRequest, type TermKey, type TermsForm } from '../../utils/floating'
import { formatDateTime } from '../../utils/format'
import type { DayCount, InitialRateBasis, RateTerms, ResetEffect } from '../../types/floating'
import { Caveat } from './shared'

const SOURCE_KEYS: TermKey[] = ['benchmark_name', 'spread', 'day_count', 'reset_frequency_months', 'first_reset_date', 'reference_lag_days', 'reset_effect', 'initial_rate_basis']

export function RateTermsPanel({ contractId, onChanged }: { contractId: string; onChanged: () => void }) {
  const { canWrite } = useAuth()
  const toast = useToast()
  const terms = useAsync((signal) => floatingApi.getTerms(contractId, { signal }), [contractId])
  const versions = useAsync((signal) => floatingApi.termsVersions(contractId, { signal }), [contractId, terms.data?.version, terms.data?.status])
  const [form, setForm] = useState<TermsForm>(emptyForm())
  const [problems, setProblems] = useState<string[]>([])
  useEffect(() => {
    if (terms.data) setForm(formFromTerms(terms.data))
    else if (terms.error instanceof ApiError && terms.error.isNotFound) setForm(emptyForm())
  }, [terms.data, terms.error])

  const save = useMutation((signal, t: TermsForm) => {
    const r = termsRequest(t)
    if (!r.body) return Promise.reject(new Error(r.problems.join(' ')))
    return floatingApi.saveTerms(contractId, r.body, { signal })
  })
  const confirm = useMutation((signal) => floatingApi.confirmTerms(contractId, { signal }))

  const set = <K extends keyof TermsForm>(k: K, v: TermsForm[K]) => setForm((f) => ({ ...f, [k]: v }))
  const setSource = (k: TermKey, part: 'document' | 'clause', v: string) =>
    setForm((f) => ({ ...f, sources: { ...f.sources, [k]: { document: '', ...f.sources[k], [part]: v } } }))

  const onSave = async () => {
    const r = termsRequest(form)
    setProblems(r.problems)
    if (!r.body) return
    const saved = await save.run(form)
    if (saved) {
      terms.setData(saved)
      toast.success('Draft saved', `Version ${saved.version}${saved.missing_terms.length ? ` · ${saved.missing_terms.length} term(s) still missing` : ''}`)
      onChanged()
    }
  }
  const onConfirm = async () => {
    const c = await confirm.run()
    if (c) {
      terms.setData(c)
      toast.success('Terms confirmed', 'Calculations can now use version ' + c.version)
      onChanged()
    }
  }

  if (terms.loading) return <SkeletonRows rows={6} />
  const t: RateTerms | undefined = terms.data
  const missing = t?.missing_terms ?? []
  const stated = form.initial_rate_basis === 'STATED_RATE'

  return (
    <div className="space-y-5">
      <Panel
        title="Floating-rate contract terms"
        eyebrow="Step 3"
        actions={t && <Badge tone={t.status === 'CONFIRMED' ? 'ok' : 'warn'}>{t.status === 'CONFIRMED' ? `Confirmed · v${t.version}` : `Draft · v${t.version}`}</Badge>}
      >
        <div className="space-y-4">
          <Caveat>
            Enter each term exactly as the contract states it. Anything you leave blank is listed as missing and is <strong>not assumed</strong>.
            No calculation runs until every term is present and you confirm. Saving again creates a new version that must be confirmed afresh.
          </Caveat>
          {missing.length > 0 && (
            <p role="status" className="text-sm text-warn">
              Missing: {missing.map((m) => TERM_LABELS[m as TermKey] ?? m).join(', ')}.
            </p>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Benchmark" value={form.benchmark_name} onChange={(e) => set('benchmark_name', e.target.value)} hint="Must match a loaded benchmark name" />
            <Input label="Spread over benchmark (%)" inputMode="decimal" value={form.spread_percent} onChange={(e) => set('spread_percent', e.target.value)} hint="For example 2.75" />
            <Select label="Day-count convention" value={form.day_count} onChange={(e) => set('day_count', e.target.value as DayCount | '')}>
              <option value="">Not stated: leave blank</option>
              <option value="ACT_365">Actual / 365</option>
              <option value="ACT_360">Actual / 360</option>
              <option value="THIRTY_360">30 / 360 (US bond basis)</option>
              <option value="EQUAL_MONTHLY">Equal monthly (annual rate / 12)</option>
            </Select>
            <Input label="Reset frequency (months)" inputMode="numeric" value={form.reset_frequency_months} onChange={(e) => set('reset_frequency_months', e.target.value)} />
            <Input label="First reset date" type="date" value={form.first_reset_date} onChange={(e) => set('first_reset_date', e.target.value)} />
            <Input label="Benchmark reference lag (days)" inputMode="numeric" value={form.reference_lag_days} onChange={(e) => set('reference_lag_days', e.target.value)} hint="0 = benchmark on the reset date itself" />
            <Select label="Effect of a reset" value={form.reset_effect} onChange={(e) => set('reset_effect', e.target.value as ResetEffect | '')}>
              <option value="">Not stated: leave blank</option>
              <option value="RECALC_EMI">EMI recalculated, tenure unchanged</option>
              <option value="EXTEND_TENURE">EMI unchanged, tenure changes</option>
            </Select>
            <Select label="Rate before the first reset" value={form.initial_rate_basis} onChange={(e) => set('initial_rate_basis', e.target.value as InitialRateBasis | '')}>
              <option value="">Not stated: leave blank</option>
              <option value="STATED_RATE">A rate stated in the contract</option>
              <option value="BENCHMARK_AT_DISBURSEMENT">Benchmark at disbursement + spread</option>
            </Select>
            {stated && <Input label="Stated initial rate (%)" inputMode="decimal" value={form.initial_rate_percent} onChange={(e) => set('initial_rate_percent', e.target.value)} />}
          </div>

          <div>
            <p className="eyebrow">Where each term appears in your documents (recommended)</p>
            <div className="mt-2 space-y-2">
              {SOURCE_KEYS.map((k) => (
                <div key={k} className="grid items-end gap-2 border-b border-hairline/60 pb-2 sm:grid-cols-[14rem_1fr_10rem]">
                  <span className="pb-2 text-sm font-medium text-ink">{TERM_LABELS[k]}</span>
                  <Input label="Document" placeholder="Document (e.g. Sanction letter)" value={form.sources[k]?.document ?? ''} onChange={(e) => setSource(k, 'document', e.target.value)} />
                  <Input label="Clause" placeholder="Clause" value={form.sources[k]?.clause ?? ''} onChange={(e) => setSource(k, 'clause', e.target.value)} />
                </div>
              ))}
            </div>
            <p className="mt-2 text-xs text-mauve-ink">Documents are not uploaded or read by LedgerTwin. These references are your own notes and appear in the audit report.</p>
          </div>

          {problems.length > 0 && <ul role="alert" className="list-disc pl-5 text-sm text-crit">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
          {save.error != null && <p role="alert" className="text-sm text-crit">{describeError(save.error)}</p>}
          {confirm.error != null && <p role="alert" className="text-sm text-crit">{describeError(confirm.error)}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" icon={<Save className="h-4 w-4" />} loading={save.pending} disabled={!canWrite} onClick={onSave}>Save as draft</Button>
            <Button variant="primary" icon={<CheckCircle2 className="h-4 w-4" />} loading={confirm.pending} disabled={!canWrite || !t || !t.ready_to_confirm} onClick={onConfirm}>
              Confirm these terms
            </Button>
            {t?.confirmed_at && <span className="text-xs text-mauve-ink">Confirmed by {t.confirmed_by} on {formatDateTime(t.confirmed_at)}</span>}
          </div>
        </div>
      </Panel>
      {versions.data && versions.data.total > 0 && (
        <Panel title="Version history" eyebrow="Audit trail">
          <ul className="divide-y divide-hairline text-sm">
            {[...versions.data.versions].reverse().map((v) => (
              <li key={v.version} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
                <span className="num font-semibold">v{v.version}</span>
                <Badge tone={v.status === 'CONFIRMED' ? 'ok' : 'warn'}>{v.status === 'CONFIRMED' ? 'Confirmed' : 'Draft'}</Badge>
                <span className="text-mauve-ink">Saved {formatDateTime(v.created_at)} by {v.created_by ?? 'unknown'}</span>
                {v.confirmed_at && <span className="text-mauve-ink">· confirmed {formatDateTime(v.confirmed_at)} by {v.confirmed_by}</span>}
                {v.missing_terms.length > 0 && <span className="text-warn">· {v.missing_terms.length} term(s) missing</span>}
                {Object.keys(v.term_sources).length > 0 && <span className="text-mauve-ink">· {Object.keys(v.term_sources).length} source(s) recorded</span>}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  )
}
