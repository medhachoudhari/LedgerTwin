import { useMemo, useState } from 'react'

export type SortDir = 'asc' | 'desc'

/** Client-side sort + pagination state shared by all data tables. */
export function useTable<T>(
  rows: T[],
  comparators: Record<string, (a: T, b: T) => number>,
  opts: { pageSize?: number; initialSort?: { key: string; dir: SortDir } } = {},
) {
  const [sort, setSort] = useState<{ key: string; dir: SortDir } | undefined>(opts.initialSort)
  const [page, setPage] = useState(0)
  const pageSize = opts.pageSize ?? 25

  const sorted = useMemo(() => {
    if (!sort) return rows
    const cmp = comparators[sort.key]
    if (!cmp) return rows
    const out = [...rows].sort(cmp)
    return sort.dir === 'desc' ? out.reverse() : out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, sort])

  const pageCount = Math.max(1, Math.ceil(sorted.length / pageSize))
  const safePage = Math.min(page, pageCount - 1)
  const pageRows = sorted.slice(safePage * pageSize, safePage * pageSize + pageSize)

  const toggleSort = (key: string) => {
    setPage(0)
    setSort((s) => (s?.key === key ? (s.dir === 'asc' ? { key, dir: 'desc' } : undefined) : { key, dir: 'asc' }))
  }
  return { sort, toggleSort, page: safePage, setPage, pageCount, pageRows, total: sorted.length, pageSize, sorted }
}
