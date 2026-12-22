import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCheck, Eye, RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, qs, type Alert } from '../api'
import { EmptyState, ErrorState, LocationSelect, Notice, Panel, SeverityBadge, Skeleton } from '../components/ui'
import { fmtIST, fmtNum, KIND_LABEL, toCSV } from '../lib'
import { useAuth, useLocations } from '../state'

export default function Alerts() {
  const [params] = useSearchParams()
  const { can } = useAuth()
  const qc = useQueryClient()
  const locs = useLocations().data ?? []
  const [status, setStatus] = useState('open')
  const [severity, setSeverity] = useState('')
  const [kind, setKind] = useState('')
  const [location, setLocation] = useState(params.get('location') ?? 'TPCODL')
  const focus = Number(params.get('focus')) || null
  const q = useQuery({ queryKey: ['alerts', status, severity, kind, location],
    queryFn: () => api<{ alerts: Alert[]; counts: any }>(`/api/alerts${qs({ status, severity, kind, location })}`), refetchInterval: 30_000 })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['alerts'] }); qc.invalidateQueries({ queryKey: ['notifications'] }); qc.invalidateQueries({ queryKey: ['kpis'] }) }
  const act = useMutation({ mutationFn: ({ id, action, note }: { id: number; action: string; note: string }) => api(`/api/alerts/${id}/${action}`, { body: { note } }), onSuccess: refresh })
  const evalNow = useMutation({ mutationFn: () => api<any>('/api/alerts/evaluate', { method: 'POST' }), onSuccess: refresh })
  useEffect(() => { if (focus) document.getElementById(`alert-${focus}`)?.scrollIntoView({ block: 'center' }) }, [focus, q.data])
  const c = q.data?.counts
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-s1 p-2.5">
        <LocationSelect value={location} onChange={setLocation} locations={locs} label="Location (includes everything inside it)" className="min-w-[260px] flex-1 sm:flex-none sm:w-[360px]" />
        <select className="input" aria-label="Status" value={status} onChange={e => setStatus(e.target.value)}>
          <option value="open">Open (New + Acknowledged)</option><option value="new">New</option><option value="acknowledged">Acknowledged</option><option value="resolved">Resolved</option><option value="">All</option>
        </select>
        <select className="input" aria-label="Severity" value={severity} onChange={e => setSeverity(e.target.value)}>
          <option value="">All severities</option><option value="critical">Critical</option><option value="warning">Warning</option>
        </select>
        <select className="input" aria-label="Kind" value={kind} onChange={e => setKind(e.target.value)}>
          <option value="">All kinds</option>{Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {can('admin') && <button className="btn" onClick={() => evalNow.mutate()} disabled={evalNow.isPending}><RefreshCw size={15} /> Check rules now</button>}
        {q.data && <button className="btn" onClick={() => toCSV(q.data.alerts as any, 'alerts.csv')}>CSV</button>}
      </div>
      {evalNow.data && <Notice>Rules checked: {evalNow.data.created} new, {evalNow.data.updated} updated (no duplicates), {evalNow.data.cleared} cleared.</Notice>}
      {act.isError && <ErrorState error={act.error} />}
      {c && <p className="text-sm text-t2">Open across all locations: <b className="text-crit">{c.critical} critical</b> · <b className="text-warn">{c.warning} warning</b> · {c.new} new · {c.acknowledged} acknowledged</p>}
      <Panel title="Alerts" subtitle="One alert per location and kind while it is open; a repeat updates it. Operators acknowledge, then resolve.">
        {q.isLoading && <Skeleton h={300} />}
        {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
        {q.data && !q.data.alerts.length && <EmptyState title="No alerts match these filters" />}
        <ul className="flex flex-col gap-2">
          {q.data?.alerts.map(a => <AlertRow key={a.id} a={a} focus={a.id === focus} canAct={can('operator')} onAct={(action, note) => act.mutate({ id: a.id, action, note })} busy={act.isPending} />)}
        </ul>
      </Panel>
    </div>
  )
}

function AlertRow({ a, focus, canAct, onAct, busy }: { a: Alert; focus: boolean; canAct: boolean; onAct: (action: string, note: string) => void; busy: boolean }) {
  const [note, setNote] = useState('')
  return (
    <li id={`alert-${a.id}`} className={`rounded-lg border p-3 ${focus ? 'border-accent ring-2 ring-accent' : 'border-line'} ${a.status === 'resolved' ? 'opacity-70' : ''}`}>
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={a.severity} />
        <b>{a.location_name}</b><span className="text-sm text-t2">{KIND_LABEL[a.kind]} · {a.source === 'forecast' ? 'forecast' : 'measured'}</span>
        <span className="ml-auto rounded-full border border-line px-2 py-0.5 text-xs capitalize">{a.status}</span>
      </div>
      <p className="mt-1 text-sm">{a.reason}</p>
      <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4 lg:grid-cols-6">
        <div><dt className="text-t2">Expected time</dt><dd className="tabular">{fmtIST(a.expected_time)}</dd></div>
        <div><dt className="text-t2">Value</dt><dd className="tabular">{fmtNum(a.value, 2)} {a.unit}</dd></div>
        <div><dt className="text-t2">Limit</dt><dd className="tabular">{fmtNum(a.limit, 2)} {a.unit}</dd></div>
        <div><dt className="text-t2">First seen</dt><dd className="tabular">{a.first_seen?.replace('T', ' ')} UTC</dd></div>
        <div><dt className="text-t2">Condition</dt><dd>{a.condition_active ? 'Still active' : 'Cleared'}</dd></div>
        <div><dt className="text-t2">Location code</dt><dd>{a.location_code}</dd></div>
      </dl>
      {(a.ack_by || a.resolved_by) && (
        <p className="mt-1 text-xs text-t2">{a.ack_by && `Acknowledged by ${a.ack_by} at ${a.ack_at?.replace('T', ' ')} UTC. `}{a.resolved_by && `Resolved by ${a.resolved_by} at ${a.resolved_at?.replace('T', ' ')} UTC.`}</p>
      )}
      {a.note && <pre className="mt-1 whitespace-pre-wrap text-xs text-t2">{a.note}</pre>}
      {canAct && a.status !== 'resolved' && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input className="input min-w-0 flex-1" placeholder="Note (optional)" value={note} onChange={e => setNote(e.target.value)} aria-label="Note" maxLength={1000} />
          {a.status === 'new' && <button className="btn btn-sm" disabled={busy} onClick={() => onAct('acknowledge', note)}><Eye size={14} /> Acknowledge</button>}
          {a.status === 'acknowledged' && <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => onAct('resolve', note)}><CheckCheck size={14} /> Resolve</button>}
        </div>
      )}
    </li>
  )
}
