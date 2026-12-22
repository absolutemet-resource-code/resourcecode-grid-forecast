import { AlertOctagon, AlertTriangle, CheckCircle2, CircleSlash, Info, Loader2, ShieldAlert, ShieldCheck, ShieldX } from 'lucide-react'
import type { ReactNode } from 'react'
import { useMemo, useState } from 'react'
import type { Loc, Provenance } from '../api'
import { LEVEL_LABEL, QUALITY, STATUS, type StatusKey } from '../lib'

export function StatusBadge({ status, size = 'sm', label }: { status: StatusKey | string; size?: 'sm' | 'lg'; label?: string }) {
  const s = STATUS[(status as StatusKey)] ?? STATUS.no_data
  const Icon = status === 'critical' ? AlertOctagon : status === 'warning' ? AlertTriangle : status === 'normal' ? CheckCircle2 : CircleSlash
  const big = size === 'lg'
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full font-medium ${big ? 'px-3 py-1 text-sm' : 'px-2 py-0.5 text-xs'}`}
      style={{ color: s.color, background: `${s.color}1f`, border: `1px solid ${s.color}55` }}>
      <Icon size={big ? 16 : 13} aria-hidden /> {label ?? s.label}
    </span>
  )
}

export function QualityBadge({ status }: { status?: string }) {
  if (!status) return null
  const q = QUALITY[status as keyof typeof QUALITY] ?? QUALITY.no_data
  const Icon = status === 'valid' ? ShieldCheck : status === 'needs_review' ? ShieldAlert : status === 'rejected' ? ShieldX : CircleSlash
  return (
    <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium"
      style={{ color: q.color, background: `${q.color}1a` }} title={`Data quality: ${q.label}`}>
      <Icon size={12} aria-hidden /> {q.label}
    </span>
  )
}

export function SeverityBadge({ severity }: { severity: string }) {
  return <StatusBadge status={severity === 'critical' ? 'critical' : 'warning'} />
}

export function Spinner({ label = 'Loading' }: { label?: string }) {
  return <span className="inline-flex items-center gap-2 text-t2 text-sm"><Loader2 className="animate-spin" size={16} aria-hidden />{label}…</span>
}

export function Skeleton({ h = 200 }: { h?: number }) {
  return <div className="skeleton w-full" style={{ height: h }} aria-busy="true" aria-label="Loading" />
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 rounded-lg border border-crit/40 bg-crit/10 p-4 text-sm">
      <span className="flex items-center gap-2 font-medium text-crit"><AlertOctagon size={16} aria-hidden /> Could not load this</span>
      <span className="text-t1">{error instanceof Error ? error.message : String(error)}</span>
      {retry && <button className="btn btn-sm" onClick={retry}>Try again</button>}
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-1 rounded-lg border border-dashed border-line p-6 text-center text-sm">
      <span className="flex items-center gap-2 font-medium text-t1"><Info size={16} aria-hidden /> {title}</span>
      {children && <span className="text-t2 max-w-md">{children}</span>}
    </div>
  )
}

/** Card with title, actions and the provenance line every chart must show. */
export function Panel({ title, subtitle, actions, provenance, children, className = '', badge }: {
  title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; provenance?: Provenance | null; children: ReactNode; className?: string; badge?: ReactNode
}) {
  return (
    <section className={`flex min-w-0 flex-col rounded-xl border border-line bg-s1 ${className}`}>
      <header className="flex flex-wrap items-start justify-between gap-2 px-4 pt-3">
        <div className="min-w-0">
          <h2 className="flex flex-wrap items-center gap-2 text-[15px] font-semibold text-t1">{title}{badge}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-t2">{subtitle}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-1.5">{actions}</div>}
      </header>
      <div className="min-w-0 flex-1 px-4 py-3">{children}</div>
      {provenance && <ProvenanceLine p={provenance} />}
    </section>
  )
}

export function ProvenanceLine({ p }: { p: Provenance }) {
  return (
    <footer className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line px-4 py-2 text-[11px] text-t2">
      <span title={p.source} className="max-w-[40ch] truncate">Source: {p.source}</span>
      {p.updated && <span>Data built: {p.updated}</span>}
      {p.forecast_run && <span>Forecast run: {p.forecast_run}</span>}
      {p.quality && <span className="inline-flex items-center gap-1">Quality: <QualityBadge status={p.quality} /></span>}
    </footer>
  )
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-line bg-s2 p-0.5">
      {options.map(o => (
        <button key={o.value} role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={`rounded-md px-2.5 py-1 text-xs font-medium ${value === o.value ? 'bg-accent text-white' : 'text-t2 hover:text-t1'}`}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Kpi({ label, value, unit, sub, status, icon }: {
  label: string; value: ReactNode; unit?: string; sub?: ReactNode; status?: ReactNode; icon?: ReactNode
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-xl border border-line bg-s1 p-4">
      <div className="flex items-center justify-between gap-2 text-xs font-medium uppercase tracking-wide text-t2">
        <span className="flex items-center gap-1.5">{icon}{label}</span>{status}
      </div>
      <div className="tabular truncate text-3xl font-semibold leading-tight text-t1">
        {value}{unit && <span className="ml-1 text-base font-medium text-t2">{unit}</span>}
      </div>
      {sub && <div className="text-xs text-t2">{sub}</div>}
    </div>
  )
}

/** Searchable location picker grouped by level. Rejected locations are shown but disabled. */
export function LocationSelect({ value, onChange, locations, levels, className = '', label = 'Location' }: {
  value: string; onChange: (code: string) => void; locations: Loc[]; levels?: string[]; className?: string; label?: string
}) {
  const [q, setQ] = useState('')
  const list = useMemo(() => locations.filter(l => (!levels || levels.includes(l.level)) &&
    (!q || l.name.toLowerCase().includes(q.toLowerCase()) || l.code.toLowerCase().includes(q.toLowerCase()))), [locations, levels, q])
  const groups = ['tpcodl', 'district', 'division', 'substation'].map(lv => [lv, list.filter(l => l.level === lv)] as const).filter(([, g]) => g.length)
  return (
    <div className={`flex items-center gap-1 ${className}`}>
      <input aria-label={`Search ${label.toLowerCase()}`} className="input w-24" placeholder="Search" value={q} onChange={e => setQ(e.target.value)} />
      <select aria-label={label} className="input min-w-0 flex-1" value={value} onChange={e => onChange(e.target.value)}>
        {!list.some(l => l.code === value) && <option value={value}>{locations.find(l => l.code === value)?.name ?? value}</option>}
        {groups.map(([lv, g]) => (
          <optgroup key={lv} label={LEVEL_LABEL[lv]}>
            {g.map(l => (
              <option key={l.code} value={l.code} disabled={l.quality === 'rejected'}>
                {l.name}{l.quality === 'rejected' ? ' (rejected data)' : l.quality === 'needs_review' ? ' (needs review)' : ''}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </div>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warning' | 'critical' | 'demo'; children: ReactNode }) {
  const c = tone === 'critical' ? '#dc3c3d' : tone === 'warning' ? '#fbb315' : tone === 'demo' ? '#e24d8b' : '#338ced'
  const Icon = tone === 'critical' ? AlertOctagon : tone === 'warning' ? AlertTriangle : Info
  return (
    <div className="flex items-start gap-2 rounded-lg px-3 py-2 text-sm" style={{ background: `${c}17`, border: `1px solid ${c}55` }} role={tone === 'critical' ? 'alert' : 'status'}>
      <Icon size={16} className="mt-0.5 shrink-0" style={{ color: c }} aria-hidden /><div className="text-t1">{children}</div>
    </div>
  )
}
