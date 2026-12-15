import {
  forwardRef,
  useId,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'
import { AlertCircle, Inbox, Loader2, RefreshCw, ServerCrash } from 'lucide-react'
import { ApiError, describeError } from '../../services/http'

/* ---------- Button ---------- */
type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'
interface BtnProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  size?: 'sm' | 'md'
  loading?: boolean
  icon?: ReactNode
}
const BTN: Record<Variant, string> = {
  primary: 'bg-sage text-paper font-semibold hover:brightness-110 border border-sage',
  secondary: 'bg-soft text-ink border border-hairline hover:border-sage/60 hover:bg-[#223040]',
  ghost: 'text-mauve-ink hover:bg-soft/70 border border-transparent',
  danger: 'bg-crit text-paper font-semibold hover:brightness-110 border border-crit',
}
export function Button({ variant = 'secondary', size = 'md', loading, icon, children, className = '', disabled, ...rest }: BtnProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={`inline-flex items-center justify-center gap-2 rounded-md font-medium transition-colors disabled:opacity-50 ${
        size === 'sm' ? 'h-8 px-3 text-xs' : 'h-10 px-4 text-sm'
      } ${BTN[variant]} ${className}`}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  )
}

/* ---------- Badge ---------- */
export type Tone = 'neutral' | 'ok' | 'warn' | 'crit' | 'rose' | 'wine'
const TONES: Record<Tone, string> = {
  neutral: 'bg-soft text-mauve-ink border-hairline',
  ok: 'bg-ok-bg text-ok border-ok/25',
  warn: 'bg-warn-bg text-warn border-warn/30',
  crit: 'bg-crit-bg text-crit border-crit/25',
  rose: 'bg-rose/18 text-rose-deep border-rose/45',
  wine: 'bg-rose/25 text-ink border-rose/60',
}
export function Badge({ tone = 'neutral', children, dot, className = '' }: { tone?: Tone; children: ReactNode; dot?: boolean; className?: string }) {
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-[0.78rem] font-semibold tracking-wide ${TONES[tone]} ${className}`}>
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden />}
      {children}
    </span>
  )
}

/* ---------- Panel ---------- */
export function Panel({
  title,
  eyebrow,
  actions,
  children,
  className = '',
  bodyClassName = '',
  id,
}: {
  title?: ReactNode
  eyebrow?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
  id?: string
}) {
  return (
    <section id={id} className={`sheet ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-4 py-3 sm:px-5">
          <div className="min-w-0">
            {eyebrow && <p className="eyebrow">{eyebrow}</p>}
            {title && <h2 className="font-display text-lg leading-tight text-wine">{title}</h2>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={`p-4 sm:p-5 ${bodyClassName}`}>{children}</div>
    </section>
  )
}

/* ---------- Skeleton / states ---------- */
export function Skeleton({ className = '' }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden />
}
export function SkeletonRows({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-2.5" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-9 w-full" />
      ))}
    </div>
  )
}
export function EmptyState({ title, body, action, icon }: { title: string; body?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-4 py-10 text-center">
      <div className="mb-3 grid h-11 w-11 place-items-center rounded-full border border-hairline bg-soft/60 text-rose-deep">
        {icon ?? <Inbox className="h-5 w-5" aria-hidden />}
      </div>
      <h3 className="font-display text-lg text-wine">{title}</h3>
      {body && <p className="mt-1 max-w-md text-sm text-mauve-ink">{body}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
export function ErrorState({ error, onRetry, compact }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  const network = error instanceof ApiError && error.isNetwork
  const Icon = network ? ServerCrash : AlertCircle
  return (
    <div role="alert" className={`flex flex-col items-center text-center ${compact ? 'py-4' : 'py-10'}`}>
      <div className="mb-3 grid h-11 w-11 place-items-center rounded-full bg-crit-bg text-crit">
        <Icon className="h-5 w-5" aria-hidden />
      </div>
      <h3 className="font-display text-lg text-wine">{network ? 'Backend unreachable' : 'Something went wrong'}</h3>
      <p className="mt-1 max-w-lg break-words text-sm text-mauve-ink">{describeError(error)}</p>
      {error instanceof ApiError && !error.isNetwork && (
        <p className="mono-id mt-1 text-mauve">
          {error.code} · HTTP {error.status}
        </p>
      )}
      {onRetry && (
        <Button className="mt-4" size="sm" icon={<RefreshCw className="h-3.5 w-3.5" />} onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  )
}
/** Shown where a metric genuinely cannot be derived from available endpoints. */
export function Unavailable({ reason }: { reason: string }) {
  return (
    <span className="inline-flex items-center gap-1 text-xs text-mauve" title={reason}>
      <span className="rounded border border-dashed border-mauve/60 px-1.5 py-0.5">Unavailable</span>
    </span>
  )
}

/* ---------- Form controls ---------- */
const CONTROL =
  'w-full rounded-md border border-hairline bg-soft px-3 text-sm text-ink placeholder:text-mauve/80 transition-colors hover:border-rose focus:border-rose-deep focus:outline-none focus:ring-2 focus:ring-rose/35 disabled:bg-soft/40 disabled:text-mauve aria-[invalid=true]:border-crit aria-[invalid=true]:ring-crit/20'

interface FieldProps {
  label: string
  hint?: ReactNode
  error?: string
  required?: boolean
  className?: string
}
function FieldShell({ label, hint, error, required, className = '', htmlFor, children }: FieldProps & { htmlFor: string; children: ReactNode }) {
  return (
    <div className={className}>
      <label htmlFor={htmlFor} className="mb-1 flex items-center gap-1 text-xs font-medium text-wine">
        {label}
        {required && (
          <span className="text-crit" aria-hidden>
            *
          </span>
        )}
      </label>
      {children}
      {error ? (
        <p id={`${htmlFor}-err`} className="mt-1 text-xs text-crit">
          {error}
        </p>
      ) : hint ? (
        <p id={`${htmlFor}-hint`} className="mt-1 text-xs text-mauve-ink">
          {hint}
        </p>
      ) : null}
    </div>
  )
}
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & FieldProps & { trailing?: ReactNode }>(function Input(
  { label, hint, error, className, required, trailing, ...rest },
  ref,
) {
  const id = useId()
  return (
    <FieldShell label={label} hint={hint} error={error} required={required} className={className} htmlFor={id}>
      <div className="relative">
        <input
          ref={ref}
          id={id}
          required={required}
          aria-invalid={!!error}
          aria-describedby={error ? `${id}-err` : hint ? `${id}-hint` : undefined}
          className={`${CONTROL} h-10 ${trailing ? 'pr-11' : ''}`}
          {...rest}
        />
        {trailing && <div className="absolute inset-y-0 right-1 flex items-center">{trailing}</div>}
      </div>
    </FieldShell>
  )
})
export function Select({
  label,
  hint,
  error,
  className,
  required,
  children,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & FieldProps) {
  const id = useId()
  return (
    <FieldShell label={label} hint={hint} error={error} required={required} className={className} htmlFor={id}>
      <select id={id} aria-invalid={!!error} className={`${CONTROL} h-10 pr-8`} {...rest}>
        {children}
      </select>
    </FieldShell>
  )
}
export function Textarea({ label, hint, error, className, required, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & FieldProps) {
  const id = useId()
  return (
    <FieldShell label={label} hint={hint} error={error} required={required} className={className} htmlFor={id}>
      <textarea id={id} aria-invalid={!!error} className={`${CONTROL} min-h-24 py-2`} {...rest} />
    </FieldShell>
  )
}

/** Compact inline select for filter bars (visually-hidden label). */
export function FilterSelect({
  label,
  value,
  onChange,
  options,
  allLabel,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: Array<{ value: string; label: string }>
  allLabel: string
}) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`${CONTROL} h-9 pr-7 text-xs`}
        aria-label={label}
      >
        <option value="">{allLabel}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  )
}
export function SearchInput({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <input
      type="search"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      aria-label={placeholder}
      className={`${CONTROL} h-9 text-xs sm:w-60`}
    />
  )
}

/* ---------- Tabs ---------- */
export function Tabs<K extends string>({
  tabs,
  active,
  onChange,
  label,
}: {
  tabs: Array<{ key: K; label: string; count?: number }>
  active: K
  onChange: (k: K) => void
  label: string
}) {
  return (
    <div role="tablist" aria-label={label} className="flex gap-1 overflow-x-auto border-b border-hairline">
      {tabs.map((t) => {
        const on = t.key === active
        return (
          <button
            key={t.key}
            role="tab"
            aria-selected={on}
            onClick={() => onChange(t.key)}
            className={`-mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition-colors ${
              on ? 'border-rose-deep text-wine' : 'border-transparent text-mauve-ink hover:text-wine'
            }`}
          >
            {t.label}
            {t.count !== undefined && (
              <span className={`num rounded-full px-1.5 text-[0.78rem] ${on ? 'bg-sage text-paper' : 'bg-soft text-mauve-ink'}`}>
                {t.count}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}

/* ---------- Stat ---------- */
export function Stat({
  label,
  value,
  sub,
  tone,
  emphasize,
}: {
  label: string
  value: ReactNode
  sub?: ReactNode
  tone?: 'ok' | 'warn' | 'crit'
  emphasize?: boolean
}) {
  const color = tone === 'ok' ? 'text-ok' : tone === 'warn' ? 'text-warn' : tone === 'crit' ? 'text-crit' : 'text-wine'
  return (
    <div className="min-w-0">
      <p className="eyebrow">{label}</p>
      <div className={`num mt-1 truncate font-display leading-none ${emphasize ? 'text-3xl' : 'text-2xl'} ${color}`}>{value}</div>
      {sub && <p className="mt-1.5 text-xs text-mauve-ink">{sub}</p>}
    </div>
  )
}

export function KeyValue({ items, cols = 2 }: { items: Array<{ k: string; v: ReactNode }>; cols?: 1 | 2 | 3 }) {
  const grid = cols === 3 ? 'sm:grid-cols-2 lg:grid-cols-3' : cols === 2 ? 'sm:grid-cols-2' : ''
  return (
    <dl className={`grid gap-x-8 gap-y-3 ${grid}`}>
      {items.map((i) => (
        <div key={i.k} className="min-w-0 border-b border-hairline/70 pb-2">
          <dt className="eyebrow">{i.k}</dt>
          <dd className="mt-0.5 break-words text-sm text-ink">{i.v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}
