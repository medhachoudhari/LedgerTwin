import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTable, type SortDir } from '../../hooks/useTable'
import { EmptyState } from './ui'

export interface Column<T> {
  key: string
  header: string
  render: (row: T) => ReactNode
  /** Provide to make the column sortable. */
  compare?: (a: T, b: T) => number
  align?: 'left' | 'right'
  className?: string
  /** Hide this column below the given breakpoint (keeps tables compact on phones). */
  hideBelow?: 'sm' | 'md' | 'lg'
}

const HIDE = { sm: 'hidden sm:table-cell', md: 'hidden md:table-cell', lg: 'hidden lg:table-cell' }

interface Props<T> {
  rows: T[]
  columns: Column<T>[]
  rowKey: (r: T) => string
  caption: string
  pageSize?: number
  initialSort?: { key: string; dir: SortDir }
  onRowClick?: (r: T) => void
  selectedKey?: string | null
  emptyTitle?: string
  emptyBody?: ReactNode
  rowTone?: (r: T) => string | undefined
  /** Stick the first column when scrolling horizontally. */
  stickyFirst?: boolean
}

/**
 * Accessible, sortable, paginated table. Overflow is contained inside the component
 * so wide financial tables never cause page-level horizontal scroll.
 */
export function DataTable<T>({
  rows,
  columns,
  rowKey,
  caption,
  pageSize = 20,
  initialSort,
  onRowClick,
  selectedKey,
  emptyTitle = 'No records',
  emptyBody,
  rowTone,
  stickyFirst,
}: Props<T>) {
  const comparators = Object.fromEntries(columns.filter((c) => c.compare).map((c) => [c.key, c.compare!]))
  const t = useTable(rows, comparators, { pageSize, initialSort })

  if (rows.length === 0) return <EmptyState title={emptyTitle} body={emptyBody} />

  const from = t.page * t.pageSize + 1
  const to = Math.min(t.total, from + t.pageSize - 1)

  return (
    <div>
      <div className="-mx-4 overflow-x-auto sm:mx-0">
        <table className="w-full min-w-max border-collapse text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr className="border-y border-wine/80 bg-soft/40">
              {columns.map((c, i) => {
                const active = t.sort?.key === c.key
                return (
                  <th
                    key={c.key}
                    scope="col"
                    aria-sort={active ? (t.sort!.dir === 'asc' ? 'ascending' : 'descending') : undefined}
                    className={`px-3 py-2 text-[0.68rem] font-semibold uppercase tracking-[0.1em] text-mauve-ink ${
                      c.align === 'right' ? 'text-right' : 'text-left'
                    } ${c.hideBelow ? HIDE[c.hideBelow] : ''} ${stickyFirst && i === 0 ? 'sticky left-0 z-10 bg-[#f0e8eb]' : ''}`}
                  >
                    {c.compare ? (
                      <button
                        onClick={() => t.toggleSort(c.key)}
                        className={`inline-flex items-center gap-1 uppercase tracking-[0.1em] hover:text-wine ${
                          c.align === 'right' ? 'flex-row-reverse' : ''
                        }`}
                      >
                        {c.header}
                        {active ? (
                          t.sort!.dir === 'asc' ? (
                            <ArrowUp className="h-3 w-3" aria-hidden />
                          ) : (
                            <ArrowDown className="h-3 w-3" aria-hidden />
                          )
                        ) : (
                          <ChevronsUpDown className="h-3 w-3 opacity-40" aria-hidden />
                        )}
                      </button>
                    ) : (
                      c.header
                    )}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {t.pageRows.map((r) => {
              const k = rowKey(r)
              const selected = selectedKey === k
              return (
                <tr
                  key={k}
                  onClick={onRowClick ? () => onRowClick(r) : undefined}
                  onKeyDown={
                    onRowClick
                      ? (e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault()
                            onRowClick(r)
                          }
                        }
                      : undefined
                  }
                  tabIndex={onRowClick ? 0 : undefined}
                  aria-selected={onRowClick ? selected : undefined}
                  className={`group border-b border-hairline/80 transition-colors ${
                    onRowClick ? 'cursor-pointer hover:bg-soft/50' : ''
                  } ${selected ? 'bg-soft/70' : ''} ${rowTone?.(r) ?? ''}`}
                >
                  {columns.map((c, i) => (
                    <td
                      key={c.key}
                      className={`px-3 py-2.5 align-top ${c.align === 'right' ? 'text-right' : 'text-left'} ${
                        c.hideBelow ? HIDE[c.hideBelow] : ''
                      } ${stickyFirst && i === 0 ? 'sticky left-0 z-[1] bg-sheet group-hover:bg-[#f3ecef]' : ''} ${c.className ?? ''}`}
                    >
                      {c.render(r)}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {t.pageCount > 1 && (
        <nav className="mt-3 flex items-center justify-between text-xs text-mauve-ink" aria-label={`${caption} pagination`}>
          <span className="num">
            {from}–{to} of {t.total}
          </span>
          <div className="flex items-center gap-1">
            <button
              onClick={() => t.setPage(t.page - 1)}
              disabled={t.page === 0}
              className="grid h-8 w-8 place-items-center rounded border border-hairline hover:bg-soft disabled:opacity-40"
              aria-label="Previous page"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <span className="num px-2">
              {t.page + 1} / {t.pageCount}
            </span>
            <button
              onClick={() => t.setPage(t.page + 1)}
              disabled={t.page >= t.pageCount - 1}
              className="grid h-8 w-8 place-items-center rounded border border-hairline hover:bg-soft disabled:opacity-40"
              aria-label="Next page"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </nav>
      )}
    </div>
  )
}
