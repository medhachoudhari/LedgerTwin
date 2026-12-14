import { useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, ChevronLeft } from 'lucide-react'
import type { MatchConfidence, MatchStatus, PostedTransaction, ShadowLedgerEvent, TransactionMatch } from '../../types/api'
import { compareDecimal, isZeroDecimal } from '../../utils/decimal'
import { formatDate, formatDays, humanize } from '../../utils/format'
import { Money } from '../common/Money'
import { ConfidenceBadge, MatchStatusBadge, matchGroup } from '../common/badges'
import { EmptyState, FilterSelect, SearchInput, Tabs } from '../common/ui'

export type TwinTab = 'all' | 'matched' | 'unmatched_expected' | 'unmatched_posted' | 'info'

interface Row {
  m: TransactionMatch
  exp?: ShadowLedgerEvent
  pos?: PostedTransaction
  date: string
}

const TAB_OF = (m: TransactionMatch): TwinTab => matchGroup(m.match_status)
const CONF_ORDER: Record<MatchConfidence, number> = { EXACT: 4, HIGH: 3, MEDIUM: 2, LOW: 1, NONE: 0 }

function Side({ kind, date, title, sub, amount, currency, empty }: { kind: 'expected' | 'posted'; date?: string; title?: string; sub?: string; amount?: string; currency?: string; empty: string }) {
  if (!date && !title) {
    return <div className="flex h-full min-h-14 items-center rounded border border-dashed border-hairline px-3 text-xs italic text-mauve">{empty}</div>
  }
  return (
    <div className={`rounded border-l-2 px-3 py-1 ${kind === 'expected' ? 'border-rose bg-soft/30' : 'border-wine bg-white'}`}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="whitespace-nowrap text-xs font-medium text-wine">{formatDate(date)}</span>
        <Money value={amount} currency={currency} className="text-sm font-semibold text-ink" />
      </div>
      <p className="truncate text-xs text-mauve-ink" title={title}>{title}</p>
      {sub && <p className="mono-id truncate text-mauve" title={sub}>{sub}</p>}
    </div>
  )
}

export function MatchTwin({
  matches,
  expectedById,
  postedById,
  currency,
  loadingLookups,
  initialTab = 'all',
}: {
  matches: TransactionMatch[]
  expectedById: Map<string, ShadowLedgerEvent>
  postedById: Map<string, PostedTransaction>
  currency: string
  loadingLookups?: boolean
  initialTab?: TwinTab
}) {
  const [tab, setTab] = useState<TwinTab>(initialTab)
  const [status, setStatus] = useState('')
  const [conf, setConf] = useState('')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<'date' | 'diff' | 'conf'>('date')
  const [open, setOpen] = useState<string | null>(null)
  const [page, setPage] = useState(0)
  const PAGE = 15

  const rows = useMemo<Row[]>(
    () =>
      matches.map((m) => {
        const exp = m.shadow_event_uid ? expectedById.get(m.shadow_event_uid) : undefined
        const pos = m.posted_transaction_uid ? postedById.get(m.posted_transaction_uid) : undefined
        return { m, exp, pos, date: exp?.event_date ?? pos?.transaction_date ?? '9999-12-31' }
      }),
    [matches, expectedById, postedById],
  )

  const counts = useMemo(() => {
    const c: Record<TwinTab, number> = { all: rows.length, matched: 0, unmatched_expected: 0, unmatched_posted: 0, info: 0 }
    rows.forEach((r) => (c[TAB_OF(r.m)] += 1))
    return c
  }, [rows])

  const statuses = useMemo(() => [...new Set(matches.map((m) => m.match_status))].sort(), [matches])

  const filtered = useMemo(() => {
    const ql = q.trim().toLowerCase()
    const out = rows.filter(
      (r) =>
        (tab === 'all' || TAB_OF(r.m) === tab) &&
        (!status || r.m.match_status === status) &&
        (!conf || r.m.confidence_level === conf) &&
        (!ql ||
          [r.m.match_id, r.exp?.schedule_reference, r.exp?.description, r.pos?.external_reference, r.pos?.description, r.pos?.transaction_id, r.m.notes]
            .filter(Boolean).join(' ').toLowerCase().includes(ql)),
    )
    const abs = (v: string) => v.replace(/^-/, '')
    out.sort((a, b) =>
      sort === 'diff'
        ? compareDecimal(abs(b.m.difference_amount), abs(a.m.difference_amount)) || a.date.localeCompare(b.date)
        : sort === 'conf'
          ? CONF_ORDER[b.m.confidence_level] - CONF_ORDER[a.m.confidence_level] || a.date.localeCompare(b.date)
          : a.date.localeCompare(b.date),
    )
    return out
  }, [rows, tab, status, conf, q, sort])

  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const p = Math.min(page, pages - 1)
  const view = filtered.slice(p * PAGE, p * PAGE + PAGE)

  return (
    <div className="space-y-4">
      <Tabs
        label="Match groups"
        active={tab}
        onChange={(t) => { setTab(t); setPage(0) }}
        tabs={[
          { key: 'all', label: 'All', count: counts.all },
          { key: 'matched', label: 'Matched', count: counts.matched },
          { key: 'unmatched_expected', label: 'Unmatched expected', count: counts.unmatched_expected },
          { key: 'unmatched_posted', label: 'Unmatched posted', count: counts.unmatched_posted },
          { key: 'info', label: 'Informational', count: counts.info },
        ]}
      />
      {tab === 'info' && <p className="text-xs text-mauve-ink">Informational items are not counted as matched or unmatched: the initial disbursement, instalments not yet due as of the run date, and items outside the statement scope.</p>}
      {tab === 'unmatched_posted' && <p className="text-xs text-mauve-ink">Includes lender postings with no expected event, plus ambiguous reversals/refunds/adjustments and suspected duplicates, which the backend counts as unmatched posted.</p>}
      <div className="flex flex-wrap items-center gap-2">
        <FilterSelect label="Filter by match status" value={status} onChange={(v) => { setStatus(v); setPage(0) }} allLabel="Any match status" options={statuses.map((s: MatchStatus) => ({ value: s, label: humanize(s) }))} />
        <FilterSelect label="Filter by confidence" value={conf} onChange={(v) => { setConf(v); setPage(0) }} allLabel="Any confidence" options={(['EXACT', 'HIGH', 'MEDIUM', 'LOW', 'NONE'] as const).map((c) => ({ value: c, label: humanize(c) }))} />
        <FilterSelect label="Sort matches" value={sort} onChange={(v) => setSort(v as typeof sort)} allLabel="Sort: date" options={[{ value: 'conf', label: 'Sort: confidence' }, { value: 'diff', label: 'Sort: difference' }]} />
        <SearchInput value={q} onChange={(v) => { setQ(v); setPage(0) }} placeholder="Search reference, note, ID…" />
        <span className="num ml-auto text-xs text-mauve-ink">{filtered.length} of {rows.length}</span>
      </div>

      {loadingLookups && <p className="text-xs text-mauve-ink" role="status">Loading ledger details…</p>}

      {view.length === 0 ? (
        <EmptyState title="Nothing in this view" body="No matches fit the current tab and filters." />
      ) : (
        <div role="table" aria-label="Expected ledger versus lender transactions" className="space-y-1.5">
          <div role="row" className="hidden grid-cols-[minmax(0,1fr)_13rem_minmax(0,1fr)] gap-3 px-1 text-[0.68rem] font-semibold uppercase tracking-[0.1em] text-mauve-ink md:grid">
            <span role="columnheader">Expected ledger (Shadow)</span>
            <span role="columnheader" className="text-center">Match</span>
            <span role="columnheader">Lender statement (actual)</span>
          </div>
          {view.map(({ m, exp, pos }) => {
            const isOpen = open === m.match_id
            const zero = isZeroDecimal(m.difference_amount)
            return (
              <div key={m.match_id} role="row" className="rounded-md border border-hairline bg-sheet">
                <button
                  onClick={() => setOpen(isOpen ? null : m.match_id)}
                  aria-expanded={isOpen}
                  className="grid w-full grid-cols-1 items-stretch gap-2 p-2 text-left md:grid-cols-[minmax(0,1fr)_13rem_minmax(0,1fr)] md:gap-3"
                >
                  <div role="cell">
                    <Side kind="expected" empty="No expected event" date={exp?.event_date} title={exp ? `${humanize(exp.event_type)}${exp.instalment_number != null ? ` · Instalment ${exp.instalment_number}` : ''}` : undefined} sub={exp?.schedule_reference} amount={exp?.expected_amount} currency={exp?.currency ?? currency} />
                  </div>
                  <div role="cell" className="relative flex flex-col items-center justify-center gap-1 py-1">
                    <span className="twin-spine absolute inset-y-0 left-1/2 hidden md:block" aria-hidden />
                    <span className="relative z-10 flex flex-col items-center gap-1 bg-sheet px-2 py-0.5">
                      <MatchStatusBadge status={m.match_status} />
                      <ConfidenceBadge level={m.confidence_level} />
                      {!zero || m.difference_days ? (
                        <span className="num text-xs">
                          <Money value={m.difference_amount} currency={currency} signed variance />
                          {m.difference_days != null && m.difference_days !== 0 && <span className="ml-1 text-mauve-ink">· {formatDays(m.difference_days)}</span>}
                        </span>
                      ) : <span className="text-xs text-ok">No difference</span>}
                    </span>
                  </div>
                  <div role="cell" className="flex items-stretch gap-1">
                    <div className="min-w-0 flex-1">
                      <Side kind="posted" empty="No lender transaction" date={pos?.transaction_date} title={pos ? `${humanize(pos.transaction_type)}${pos.description ? ` · ${pos.description}` : ''}` : undefined} sub={pos ? `${pos.external_reference ?? pos.transaction_id} · ${pos.source_file}#${pos.source_row_number}` : undefined} amount={pos?.amount} currency={pos?.currency ?? currency} />
                    </div>
                    <span className="grid w-5 place-items-center text-mauve" aria-hidden>{isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</span>
                  </div>
                </button>
                {isOpen && (
                  <div className="fade-in grid gap-4 border-t border-hairline bg-soft/25 px-4 py-3 text-xs md:grid-cols-[1fr_auto]">
                    <div>
                      <p className="eyebrow mb-1">Why this match</p>
                      <p className="text-sm leading-relaxed text-ink">{m.notes || '—'}</p>
                      <p className="mono-id mt-2 text-mauve-ink">{m.match_id}</p>
                    </div>
                    <dl className="grid grid-cols-[auto_auto] items-baseline gap-x-5 gap-y-1">
                      <dt className="text-mauve-ink">Matched amount</dt><dd className="text-right"><Money value={m.matched_amount} currency={currency} /></dd>
                      <dt className="text-mauve-ink">→ Principal</dt><dd className="text-right"><Money value={m.allocated_principal} currency={currency} /></dd>
                      <dt className="text-mauve-ink">→ Interest</dt><dd className="text-right"><Money value={m.allocated_interest} currency={currency} /></dd>
                      <dt className="text-mauve-ink">→ Fees</dt><dd className="text-right"><Money value={m.allocated_fees} currency={currency} /></dd>
                    </dl>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {pages > 1 && (
        <nav className="flex items-center justify-between text-xs text-mauve-ink" aria-label="Match pagination">
          <span className="num">{p * PAGE + 1}–{Math.min(filtered.length, p * PAGE + PAGE)} of {filtered.length}</span>
          <div className="flex items-center gap-1">
            <button onClick={() => setPage(p - 1)} disabled={p === 0} className="grid h-8 w-8 place-items-center rounded border border-hairline hover:bg-soft disabled:opacity-40" aria-label="Previous page"><ChevronLeft className="h-4 w-4" /></button>
            <span className="num px-2">{p + 1} / {pages}</span>
            <button onClick={() => setPage(p + 1)} disabled={p >= pages - 1} className="grid h-8 w-8 place-items-center rounded border border-hairline hover:bg-soft disabled:opacity-40" aria-label="Next page"><ChevronRight className="h-4 w-4" /></button>
          </div>
        </nav>
      )}
    </div>
  )
}
