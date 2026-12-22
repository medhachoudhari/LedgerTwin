import { useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  FileCode2,
  FilePlus2,
  Lock,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Badge, Button, Input, Panel, Select, Textarea, type Tone } from '../components/common/ui'
import { useMutation } from '../hooks/useMutation'
import { useToast } from '../context/ToastContext'
import { useAuth } from '../context/AuthContext'
import { rulesApi } from '../services/api'
import { describeError } from '../services/http'
import type { DayCountConvention, RoundingMode } from '../types/api'
import type {
  RuleClauseCreateRequest,
  RulePackApproveRequest,
  RulePackCreateRequest,
  RulePackResponse,
  RuleVerifyResponse,
} from '../types/rules'

const ROUNDING_MODES: RoundingMode[] = ['ROUND_HALF_UP', 'ROUND_HALF_EVEN', 'ROUND_DOWN', 'ROUND_UP']
const DAY_COUNTS: DayCountConvention[] = ['EQUAL_MONTHLY', 'ACT_365', 'ACT_360', 'THIRTY_360']

function statusTone(status: string): Tone {
  if (status === 'APPROVED' || status === 'VERIFIED') return 'ok'
  if (status === 'REVIEW_REQUIRED') return 'warn'
  if (status === 'GAP_FOUND' || status === 'CONFLICT_FOUND' || status === 'INVARIANT_VIOLATION') return 'crit'
  return 'neutral'
}

export default function RuleWorkbench() {
  const toast = useToast()
  const { user, canWrite } = useAuth()

  // Pack creation state
  const [packName, setPackName] = useState('Retail Floating Rules')
  const [packContractId, setPackContractId] = useState('')
  const [packVersion, setPackVersion] = useState('1.0.0')
  const [packs, setPacks] = useState<RulePackResponse[]>([])
  const [activePackId, setActivePackId] = useState<string>('')

  // Clause creation state
  const [sourceFile, setSourceFile] = useState('sanction_letter.pdf')
  const [page, setPage] = useState('2')
  const [clauseText, setClauseText] = useState(
    'Interest shall accrue at RBI Repo + 2.50% on ACT/365 basis, rounded half-up to 2 decimal places. Penal charges apply solely on overdue amounts.',
  )
  const [effectiveDate, setEffectiveDate] = useState('2026-01-01')
  const [endDate, setEndDate] = useState('2026-12-31')
  const [priority, setPriority] = useState('100')
  const [roundingMode, setRoundingMode] = useState<RoundingMode>('ROUND_HALF_UP')
  const [dayCount, setDayCount] = useState<DayCountConvention>('ACT_365')
  const [ratePct, setRatePct] = useState('9.00')
  const [dpdMin, setDpdMin] = useState('0')
  const [dpdMax, setDpdMax] = useState('3650')
  const [penalBase, setPenalBase] = useState<'OVERDUE_AMOUNT' | 'TOTAL_PRINCIPAL'>('OVERDUE_AMOUNT')
  const [allowNegAm, setAllowNegAm] = useState(false)
  const [explicitNegAmFlag, setExplicitNegAmFlag] = useState(false)
  const [capOrFloor, setCapOrFloor] = useState('{"min_rate_pct": "7.50", "max_rate_pct": "18.00"}')
  const [isAiSuggested, setIsAiSuggested] = useState(true)
  const [isAmbiguous, setIsAmbiguous] = useState(false)
  const [clauseErr, setClauseErr] = useState<string | null>(null)

  // Verify & approve state
  const [verifyRes, setVerifyRes] = useState<RuleVerifyResponse | undefined>(undefined)
  const [reviewerId, setReviewerId] = useState(user?.email ?? 'auditor@ledgertwin.in')
  const [approvalNotes, setApprovalNotes] = useState('')

  const activePack = packs.find((p) => p.pack_id === activePackId) ?? packs[0]

  const createMut = useMutation((signal, body: RulePackCreateRequest) => rulesApi.createPack(body, { signal }))
  const clauseMut = useMutation((signal, packId: string, body: RuleClauseCreateRequest) =>
    rulesApi.addClause(packId, body, { signal }),
  )
  const verifyMut = useMutation((signal, packId: string) => rulesApi.verifyPack(packId, { signal }))
  const approveMut = useMutation((signal, packId: string, body: RulePackApproveRequest) =>
    rulesApi.approvePack(packId, body, { signal }),
  )

  const upsertPack = (updated: RulePackResponse) => {
    setPacks((prev) => {
      const idx = prev.findIndex((p) => p.pack_id === updated.pack_id)
      if (idx === -1) return [updated, ...prev]
      return prev.map((p) => (p.pack_id === updated.pack_id ? updated : p))
    })
    setActivePackId(updated.pack_id)
  }

  const handleCreatePack = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!packName.trim()) return
    const created = await createMut.run({
      name: packName.trim(),
      contract_id: packContractId.trim() || null,
      version: packVersion.trim() || '1.0.0',
    })
    if (created) {
      upsertPack(created)
      setVerifyRes(undefined)
      toast.success('Rule pack created', `${created.pack_id} (DRAFT)`)
    }
  }

  const applyClausePreset = (preset: 'clean' | 'gap_high' | 'conflict' | 'invariant') => {
    setClauseErr(null)
    if (preset === 'clean') {
      setSourceFile('sanction_letter.pdf')
      setPage('2')
      setClauseText(
        'Interest accrues at RBI Repo + 2.50% (9.00% effective) on ACT/365 rounded half-up. Penal interest applies only on overdue amounts.',
      )
      setEffectiveDate('2026-01-01')
      setEndDate('2026-12-31')
      setPriority('100')
      setRoundingMode('ROUND_HALF_UP')
      setDayCount('ACT_365')
      setRatePct('9.00')
      setDpdMin('0')
      setDpdMax('30')
      setPenalBase('OVERDUE_AMOUNT')
      setAllowNegAm(false)
      setExplicitNegAmFlag(false)
    } else if (preset === 'gap_high') {
      setSourceFile('sanction_letter.pdf')
      setPage('3')
      setClauseText('For DPD 61–365 days, penal charge applies on overdue instalment only.')
      setEffectiveDate('2026-01-01')
      setEndDate('2026-12-31')
      setPriority('100')
      setDpdMin('61')
      setDpdMax('365')
      setPenalBase('OVERDUE_AMOUNT')
      setAllowNegAm(false)
    } else if (preset === 'conflict') {
      setSourceFile('kfs_addendum.pdf')
      setPage('1')
      setClauseText('Contradictory addendum: 12.00% p.a. rounded down at the same priority 100.')
      setEffectiveDate('2026-06-01')
      setEndDate('2026-12-31')
      setPriority('100')
      setRoundingMode('ROUND_DOWN')
      setRatePct('12.00')
      setDpdMin('0')
      setDpdMax('3650')
    } else {
      setSourceFile('penal_schedule.pdf')
      setPage('4')
      setClauseText('Penal rate applies on total outstanding principal and unpaid interest may capitalise.')
      setEffectiveDate('2026-01-01')
      setEndDate('2026-12-31')
      setPriority('100')
      setPenalBase('TOTAL_PRINCIPAL')
      setAllowNegAm(true)
      setExplicitNegAmFlag(false)
    }
  }

  const handleAddClause = async (e: React.FormEvent) => {
    e.preventDefault()
    setClauseErr(null)
    if (!activePack) return setClauseErr('Create a rule pack first.')
    const pNum = Number(page)
    const prioNum = Number(priority)
    const dMin = Number(dpdMin)
    const dMax = Number(dpdMax)
    if (!/^\d+$/.test(page) || pNum < 1) return setClauseErr('Page must be >= 1.')
    if (!/^\d+$/.test(priority) || prioNum < 1) return setClauseErr('Priority must be >= 1.')
    if (!/^\d+$/.test(dpdMin) || !/^\d+$/.test(dpdMax) || dMax < dMin) {
      return setClauseErr('DPD range must be valid non-negative integers with DPD max >= DPD min.')
    }

    let parsedCap: Record<string, unknown> | string | null = null
    if (capOrFloor.trim()) {
      try {
        parsedCap = JSON.parse(capOrFloor)
      } catch {
        parsedCap = capOrFloor.trim()
      }
    }

    const updated = await clauseMut.run(activePack.pack_id, {
      source_file: sourceFile.trim(),
      page: pNum,
      clause_text: clauseText.trim(),
      effective_date: effectiveDate,
      end_date: endDate || null,
      priority: prioNum,
      rounding_mode: roundingMode,
      day_count_convention: dayCount,
      cap_or_floor: parsedCap,
      exception_condition: {
        dpd_min: dMin,
        dpd_max: dMax,
      },
      rule_ast: {
        rate_pct: ratePct.trim(),
        penal_base: penalBase,
        allow_negative_amortization: allowNegAm,
        explicit_negative_amortization_flag: explicitNegAmFlag,
      },
      is_ai_suggested: isAiSuggested,
      is_ambiguous: isAmbiguous,
    })
    if (updated) {
      upsertPack(updated)
      setVerifyRes(undefined)
      toast.success('Prose-locked clause added', `${updated.pack_id} · ${updated.status}`)
    }
  }

  const handleVerify = async () => {
    if (!activePack) return
    const res = await verifyMut.run(activePack.pack_id)
    if (res) {
      setVerifyRes(res)
      setPacks((prev) =>
        prev.map((p) =>
          p.pack_id === res.pack_id
            ? { ...p, status: res.pack_status, verification_status: res.status }
            : p,
        ),
      )
      if (res.status === 'VERIFIED') toast.success('ActuVerify Z3 passed', 'No gaps, conflicts, or invariant violations')
      else toast.push('warning', 'ActuVerify found issues', res.status)
    }
  }

  const handleApprove = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activePack) return
    const updated = await approveMut.run(activePack.pack_id, {
      reviewer_id: reviewerId.trim(),
      notes: approvalNotes.trim() || null,
    })
    if (updated) {
      upsertPack(updated)
      toast.success('Rule pack approved', `Signed off by ${updated.approved_by}`)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        folio="10"
        title="Rule Workbench & ActuVerify"
        lede="Catala-style prose-locked contract rules verified offline at compile time with Z3 (QF_LRA) before human sign-off."
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,24rem)_minmax(0,1fr)]">
        <div className="space-y-6">
          <Panel eyebrow="Step 1 · Versioned container" title="Create Rule Pack">
            <form onSubmit={handleCreatePack} className="space-y-3">
              <Input label="Pack name" required value={packName} onChange={(e) => setPackName(e.target.value)} />
              <div className="grid gap-3 sm:grid-cols-2">
                <Input label="Contract ID (optional)" value={packContractId} onChange={(e) => setPackContractId(e.target.value)} placeholder="LN-2026-001" />
                <Input label="Version" required value={packVersion} onChange={(e) => setPackVersion(e.target.value)} />
              </div>
              {Boolean(createMut.error) && (
                <p role="alert" className="rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
                  {describeError(createMut.error)}
                </p>
              )}
              <Button type="submit" variant="primary" icon={<FilePlus2 className="h-4 w-4" />} loading={createMut.pending} disabled={!canWrite} className="w-full">
                Create Rule Pack (DRAFT)
              </Button>
            </form>

            {packs.length > 0 && (
              <div className="mt-4 border-t border-hairline pt-4">
                <p className="eyebrow mb-2">Session Rule Packs</p>
                <div className="space-y-1.5">
                  {packs.map((p) => (
                    <button
                      key={p.pack_id}
                      type="button"
                      onClick={() => {
                        setActivePackId(p.pack_id)
                        setVerifyRes(undefined)
                      }}
                      className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-xs transition-colors ${
                        p.pack_id === activePack?.pack_id
                          ? 'border-sage bg-soft text-ink'
                          : 'border-hairline bg-sheet text-mauve-ink hover:text-ink'
                      }`}
                    >
                      <span className="truncate font-medium">
                        <span className="mono-id text-wine">{p.pack_id}</span> · {p.name}
                      </span>
                      <Badge tone={statusTone(p.status)}>{p.status}</Badge>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </Panel>

          {activePack && (
            <Panel
              eyebrow="Step 3 · Compile-time Z3 & Human Sign-Off"
              title="ActuVerify & Approval"
              actions={<Badge tone={statusTone(activePack.status)}>{activePack.status}</Badge>}
            >
              <div className="space-y-4">
                <Button
                  type="button"
                  variant="secondary"
                  icon={<Cpu className="h-4 w-4" />}
                  loading={verifyMut.pending}
                  disabled={!canWrite || activePack.clauses.length === 0}
                  onClick={handleVerify}
                  className="w-full"
                >
                  Verify with Z3 (ActuVerify)
                </Button>

                {Boolean(verifyMut.error) && (
                  <p role="alert" className="rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
                    {describeError(verifyMut.error)}
                  </p>
                )}

                {verifyRes && (
                  <div
                    role="status"
                    className={`rounded-lg border p-3.5 text-xs ${
                      verifyRes.status === 'VERIFIED' ? 'border-ok/35 bg-ok-bg text-ink' : 'border-crit/35 bg-crit-bg text-ink'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 font-semibold">
                        {verifyRes.status === 'VERIFIED' ? (
                          <CheckCircle2 className="h-4 w-4 text-ok" aria-hidden />
                        ) : (
                          <AlertTriangle className="h-4 w-4 text-crit" aria-hidden />
                        )}
                        Proof Result:
                      </span>
                      <div className="flex items-center gap-1.5">
                        <Badge tone="neutral">{verifyRes.logic}</Badge>
                        <Badge tone={statusTone(verifyRes.status)}>{verifyRes.status}</Badge>
                      </div>
                    </div>

                    {verifyRes.findings.length === 0 ? (
                      <p className="mt-2 text-mauve-ink">
                        All 3 QF_LRA properties verified: Gap Detection (∅), Conflict Detection (⊛), and Regulatory Invariants.
                      </p>
                    ) : (
                      <ul className="mt-2.5 space-y-2">
                        {verifyRes.findings.map((f, idx) => (
                          <li key={idx} className="rounded border border-hairline bg-paper/70 p-2.5">
                            <p className="font-semibold text-crit">{f.code} · {f.property}</p>
                            <p className="mt-0.5 text-ink">{f.message}</p>
                            <pre className="mt-1.5 overflow-x-auto rounded bg-soft/80 p-2 text-[0.75rem] text-mauve-ink">
                              {JSON.stringify(f.counterexample, null, 2)}
                            </pre>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {activePack.status === 'APPROVED' ? (
                  <div className="rounded-lg border border-ok/35 bg-ok-bg p-3 text-xs text-ink">
                    <p className="flex items-center gap-1.5 font-semibold text-ok">
                      <Lock className="h-4 w-4" aria-hidden /> Approved &amp; Locked
                    </p>
                    <p className="mt-1 text-mauve-ink">Signed off by {activePack.approved_by} (logged in audit_edit_logs).</p>
                  </div>
                ) : (
                  <form onSubmit={handleApprove} className="space-y-3 border-t border-hairline pt-4">
                    <Input
                      label="Human Reviewer ID"
                      required
                      value={reviewerId}
                      onChange={(e) => setReviewerId(e.target.value)}
                      hint="Explicit human reviewer email/ID required (cannot be 'system')."
                    />
                    <Input
                      label="Sign-off notes (optional)"
                      value={approvalNotes}
                      onChange={(e) => setApprovalNotes(e.target.value)}
                      placeholder="Verified against KFS p.2"
                    />
                    {Boolean(approveMut.error) && (
                      <p role="alert" className="rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
                        {describeError(approveMut.error)}
                      </p>
                    )}
                    <Button
                      type="submit"
                      variant="primary"
                      icon={<ShieldCheck className="h-4 w-4" />}
                      loading={approveMut.pending}
                      disabled={!canWrite}
                      className="w-full"
                    >
                      Approve Rule Pack
                    </Button>
                  </form>
                )}
              </div>
            </Panel>
          )}
        </div>

        <div className="space-y-6">
          <Panel
            eyebrow="Step 2 · Prose-locked rule AST"
            title={activePack ? `Add Clause to ${activePack.pack_id}` : 'Add Prose-Locked Clause'}
            actions={
              <div className="flex flex-wrap gap-1.5">
                <button type="button" onClick={() => applyClausePreset('clean')} className="rounded border border-hairline bg-soft px-2 py-1 text-xs text-mauve-ink hover:text-ink">
                  <Sparkles className="mr-1 inline h-3 w-3" /> Clean (0–30 DPD)
                </button>
                <button type="button" onClick={() => applyClausePreset('gap_high')} className="rounded border border-hairline bg-soft px-2 py-1 text-xs text-mauve-ink hover:text-ink">
                  Gap (61–365 DPD)
                </button>
                <button type="button" onClick={() => applyClausePreset('conflict')} className="rounded border border-hairline bg-soft px-2 py-1 text-xs text-mauve-ink hover:text-ink">
                  Conflict
                </button>
                <button type="button" onClick={() => applyClausePreset('invariant')} className="rounded border border-hairline bg-soft px-2 py-1 text-xs text-mauve-ink hover:text-ink">
                  Invariant Violation
                </button>
              </div>
            }
          >
            <form onSubmit={handleAddClause} className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <Input label="Source file" required value={sourceFile} onChange={(e) => setSourceFile(e.target.value)} className="sm:col-span-2" />
                <Input label="Page" required inputMode="numeric" value={page} onChange={(e) => setPage(e.target.value)} />
              </div>
              <Textarea
                label="Verbatim contract clause prose"
                required
                value={clauseText}
                onChange={(e) => setClauseText(e.target.value)}
                hint="SHA-256 hashed on the backend to lock the executable AST beneath this exact prose."
              />
              <div className="grid gap-3 sm:grid-cols-3">
                <Input label="Effective date" required type="date" value={effectiveDate} onChange={(e) => setEffectiveDate(e.target.value)} />
                <Input label="End date" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
                <Input label="Priority" required inputMode="numeric" value={priority} onChange={(e) => setPriority(e.target.value)} />
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <Select label="Rounding mode" value={roundingMode} onChange={(e) => setRoundingMode(e.target.value as RoundingMode)}>
                  {ROUNDING_MODES.map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                </Select>
                <Select label="Day-count convention" value={dayCount} onChange={(e) => setDayCount(e.target.value as DayCountConvention)}>
                  {DAY_COUNTS.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </Select>
                <Input label="Rule rate (% p.a.)" inputMode="decimal" value={ratePct} onChange={(e) => setRatePct(e.target.value)} />
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <Input label="DPD min" inputMode="numeric" value={dpdMin} onChange={(e) => setDpdMin(e.target.value)} />
                <Input label="DPD max" inputMode="numeric" value={dpdMax} onChange={(e) => setDpdMax(e.target.value)} />
                <Select label="Penal charge base" value={penalBase} onChange={(e) => setPenalBase(e.target.value as 'OVERDUE_AMOUNT' | 'TOTAL_PRINCIPAL')}>
                  <option value="OVERDUE_AMOUNT">OVERDUE_AMOUNT (Compliant)</option>
                  <option value="TOTAL_PRINCIPAL">TOTAL_PRINCIPAL (Violation)</option>
                </Select>
              </div>
              <Input label="Cap / floor JSON" value={capOrFloor} onChange={(e) => setCapOrFloor(e.target.value)} />
              <div className="flex flex-wrap gap-5 text-xs text-ink">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={isAiSuggested} onChange={(e) => setIsAiSuggested(e.target.checked)} className="h-4 w-4 accent-sage" />
                  AI-suggested (forces REVIEW_REQUIRED)
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={isAmbiguous} onChange={(e) => setIsAmbiguous(e.target.checked)} className="h-4 w-4 accent-sage" />
                  Ambiguous clause
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={allowNegAm} onChange={(e) => setAllowNegAm(e.target.checked)} className="h-4 w-4 accent-sage" />
                  Allow negative amortization
                </label>
                {allowNegAm && (
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={explicitNegAmFlag} onChange={(e) => setExplicitNegAmFlag(e.target.checked)} className="h-4 w-4 accent-sage" />
                    Explicit negative amortization flag
                  </label>
                )}
              </div>

              {Boolean(clauseErr || clauseMut.error) && (
                <p role="alert" className="rounded border border-crit/30 bg-crit-bg px-3 py-2 text-xs text-crit">
                  {clauseErr ?? describeError(clauseMut.error)}
                </p>
              )}

              <Button
                type="submit"
                variant="primary"
                icon={<FileCode2 className="h-4 w-4" />}
                loading={clauseMut.pending}
                disabled={!canWrite || !activePack || activePack.status === 'APPROVED'}
              >
                Attach Prose-Locked Clause
              </Button>
            </form>
          </Panel>

          <Panel
            eyebrow="Catala-style dual view"
            title={activePack ? `Clauses (${activePack.clauses.length})` : 'Clauses'}
          >
            {!activePack || activePack.clauses.length === 0 ? (
              <p className="py-6 text-center text-sm text-mauve-ink">
                {activePack ? 'No clauses attached yet. Add a prose-locked clause above.' : 'Create a rule pack on the left to start authoring clauses.'}
              </p>
            ) : (
              <div className="space-y-4">
                {activePack.clauses.map((c) => (
                  <article key={c.clause_uid} className="rounded-lg border border-hairline bg-soft/40 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="mono-id font-semibold text-wine">{c.clause_uid}</span>
                        <Badge tone={statusTone(c.status)}>{c.status}</Badge>
                        <Badge tone="neutral">Priority {c.priority}</Badge>
                        {c.is_ai_suggested && <Badge tone="warn">AI-suggested</Badge>}
                      </div>
                      <span className="mono-id text-xs text-mauve-ink">
                        {c.source_file} · p.{c.page}
                      </span>
                    </div>
                    <blockquote className="mt-2.5 border-l-2 border-rose/60 pl-3 text-sm italic text-ink">
                      &ldquo;{c.clause_text}&rdquo;
                    </blockquote>
                    <p className="mono-id mt-2 text-[0.75rem] text-mauve">
                      clause_sha256: {c.clause_sha256}
                    </p>
                    <pre className="mt-2 overflow-x-auto rounded border border-hairline bg-paper/70 p-2.5 text-[0.78rem] text-mauve-ink">
                      {JSON.stringify(
                        {
                          effective_date: c.effective_date,
                          end_date: c.end_date,
                          rounding_mode: c.rounding_mode,
                          day_count_convention: c.day_count_convention,
                          exception_condition: c.exception_condition,
                          cap_or_floor: c.cap_or_floor,
                          rule_ast: c.rule_ast,
                        },
                        null,
                        2,
                      )}
                    </pre>
                  </article>
                ))}
              </div>
            )}
          </Panel>
        </div>
      </div>
    </div>
  )
}
