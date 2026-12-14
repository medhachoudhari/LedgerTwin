import { useRef, useState } from 'react'
import { FileSpreadsheet, UploadCloud, X } from 'lucide-react'
import { formatBytes } from '../../utils/format'

export const SOFT_MAX_BYTES = 5 * 1024 * 1024 // backend default max_csv_upload_bytes (server-configurable)

export function fileProblem(f: File): string | null {
  if (!/\.csv$/i.test(f.name) && f.type !== 'text/csv') return 'This does not look like a CSV file (expected a .csv extension).'
  if (f.size === 0) return 'The file is empty.'
  return null
}

export function Dropzone({ file, onFile, disabled }: { file: File | null; onFile: (f: File | null) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const problem = file ? fileProblem(file) : null
  const large = file && file.size > SOFT_MAX_BYTES

  return (
    <div>
      <div
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-label="Upload CSV statement: drop a file here or press Enter to browse"
        aria-disabled={disabled}
        onClick={() => !disabled && input.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === 'Enter' || e.key === ' ') && !disabled) {
            e.preventDefault()
            input.current?.click()
          }
        }}
        onDragOver={(e) => {
          e.preventDefault()
          if (!disabled) setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          const f = e.dataTransfer.files?.[0]
          if (f && !disabled) onFile(f)
        }}
        className={`ledger-lines flex cursor-pointer flex-col items-center justify-center rounded-md border-2 border-dashed px-4 py-10 text-center transition-colors ${
          over ? 'border-rose-deep bg-soft' : 'border-rose/60 bg-sheet hover:bg-soft/50'
        } ${disabled ? 'cursor-not-allowed opacity-60' : ''}`}
      >
        <UploadCloud className="mb-2 h-8 w-8 text-rose-deep" aria-hidden />
        <p className="font-display text-lg text-wine">Drop the lender’s CSV statement here</p>
        <p className="mt-1 text-xs text-mauve-ink">or click to browse · UTF-8 / UTF-8-SIG · one transaction per row</p>
        <input
          ref={input}
          type="file"
          accept=".csv,text/csv"
          className="sr-only"
          tabIndex={-1}
          onChange={(e) => {
            onFile(e.target.files?.[0] ?? null)
            e.target.value = ''
          }}
        />
      </div>

      {file && (
        <div className={`mt-3 flex items-center gap-3 rounded-md border px-3 py-2.5 ${problem ? 'border-crit/40 bg-crit-bg' : 'border-hairline bg-white'}`}>
          <FileSpreadsheet className="h-5 w-5 shrink-0 text-rose-deep" aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-wine">{file.name}</p>
            <p className="num text-xs text-mauve-ink">{formatBytes(file.size)}</p>
            {problem && <p role="alert" className="mt-0.5 text-xs text-crit">{problem}</p>}
            {!problem && large && (
              <p className="mt-0.5 text-xs text-warn">Larger than the backend’s default 5 MB limit — it may be rejected (HTTP 413).</p>
            )}
          </div>
          <button onClick={() => onFile(null)} className="grid h-8 w-8 place-items-center rounded text-mauve hover:bg-soft" aria-label="Remove selected file">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  )
}
