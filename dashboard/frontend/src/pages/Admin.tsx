import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Play } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, type User } from '../api'
import { ErrorState, LocationSelect, Notice, Panel, Segmented, Skeleton } from '../components/ui'
import { fmtNum } from '../lib'
import { useAuth, useLocations } from '../state'

export default function Admin() {
  const [tab, setTab] = useState<'users' | 'thresholds' | 'locations' | 'ops' | 'audit'>('users')
  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-4">
      <Segmented label="Section" value={tab} onChange={setTab} options={[
        { value: 'users', label: 'Users' }, { value: 'thresholds', label: 'Alert thresholds' }, { value: 'locations', label: 'Capacity & coordinates' },
        { value: 'ops', label: 'Operations' }, { value: 'audit', label: 'Audit log' }]} />
      {tab === 'users' && <Users />}
      {tab === 'thresholds' && <Thresholds />}
      {tab === 'locations' && <Locations />}
      {tab === 'ops' && <Ops />}
      {tab === 'audit' && <Audit />}
    </div>
  )
}

function Users() {
  const qc = useQueryClient()
  const { user: me } = useAuth()
  const q = useQuery({ queryKey: ['users'], queryFn: () => api<User[]>('/api/users') })
  const [form, setForm] = useState({ email: '', name: '', role: 'viewer', password: '' })
  const [link, setLink] = useState<string | null>(null)
  const inv = () => qc.invalidateQueries({ queryKey: ['users'] })
  const create = useMutation({ mutationFn: () => api('/api/users', { body: form }), onSuccess: () => { inv(); setForm({ email: '', name: '', role: 'viewer', password: '' }) } })
  const patch = useMutation({ mutationFn: ({ id, body }: { id: number; body: any }) => api(`/api/users/${id}`, { method: 'PATCH', body }), onSuccess: inv })
  const reset = useMutation({ mutationFn: (id: number) => api<any>(`/api/users/${id}/reset-link`, { method: 'POST' }), onSuccess: d => setLink(d.link) })
  return (<>
    <Panel title="Add a user" subtitle="Admin: users, data and thresholds · Operator: view and acknowledge alerts · Viewer: read only">
      <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); create.mutate() }}>
        <input className="input" required type="email" placeholder="E-mail" aria-label="E-mail" value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} />
        <input className="input" required placeholder="Name" aria-label="Name" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} />
        <select className="input" aria-label="Role" value={form.role} onChange={e => setForm({ ...form, role: e.target.value })}>
          <option value="viewer">Viewer</option><option value="operator">Operator</option><option value="admin">Admin</option>
        </select>
        <input className="input" required type="password" minLength={10} placeholder="Temporary password (10+ chars)" aria-label="Temporary password" autoComplete="new-password"
          value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} />
        <button className="btn btn-primary" disabled={create.isPending}>Add user</button>
      </form>
      {create.isError && <div className="mt-2"><ErrorState error={create.error} /></div>}
    </Panel>
    {link && <Notice tone="warning">One-time reset link (60 minutes), give it to the user privately: <code className="break-all">{link}</code>
      <button className="btn btn-sm ml-2" onClick={() => navigator.clipboard.writeText(link)}><Copy size={13} /> Copy</button></Notice>}
    {patch.isError && <ErrorState error={patch.error} />}
    <Panel title="Users">
      {q.isLoading && <Skeleton h={200} />}
      <div className="overflow-x-auto">
        <table className="data">
          <thead><tr><th>Name</th><th>E-mail</th><th>Role</th><th>Active</th><th>Alert e-mails</th><th>Last sign-in (UTC)</th><th></th></tr></thead>
          <tbody>{q.data?.map(u => (
            <tr key={u.id}>
              <td>{u.name}</td><td>{u.email}</td>
              <td><select className="input" aria-label={`Role of ${u.email}`} value={u.role} disabled={u.id === me?.id} onChange={e => patch.mutate({ id: u.id, body: { role: e.target.value } })}>
                <option value="viewer">Viewer</option><option value="operator">Operator</option><option value="admin">Admin</option></select></td>
              <td><input type="checkbox" aria-label={`${u.email} active`} checked={!!u.active} disabled={u.id === me?.id} onChange={e => patch.mutate({ id: u.id, body: { active: e.target.checked } })} /></td>
              <td><input type="checkbox" aria-label={`${u.email} gets alert e-mails`} checked={u.email_alerts} onChange={e => patch.mutate({ id: u.id, body: { email_alerts: e.target.checked } })} /></td>
              <td className="text-xs">{u.last_login?.replace('T', ' ') ?? 'never'}</td>
              <td><button className="btn btn-sm" onClick={() => reset.mutate(u.id)}>Reset link</button></td>
            </tr>))}</tbody>
        </table>
      </div>
    </Panel>
  </>)
}

function Thresholds() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['thresholds'], queryFn: () => api<any[]>('/api/thresholds') })
  const [vals, setVals] = useState<Record<string, string>>({})
  useEffect(() => { if (q.data) setVals(Object.fromEntries(q.data.map(t => [t.key, String(t.value)]))) }, [q.data])
  const save = useMutation({
    mutationFn: () => api('/api/thresholds', { method: 'PUT', body: Object.fromEntries(Object.entries(vals).map(([k, v]) => [k, Number(v)])) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['thresholds'] }); qc.invalidateQueries({ queryKey: ['meta'] }) },
  })
  return (
    <Panel title="Alert thresholds" subtitle="Changes apply at the next rule check (after training, or 'Check rules now' on the Alerts page). Every change is audited.">
      {q.isLoading && <Skeleton h={300} />}
      <form onSubmit={e => { e.preventDefault(); save.mutate() }}>
        <table className="data">
          <thead><tr><th>Threshold</th><th className="num">Value</th><th>Unit</th><th>Last changed</th></tr></thead>
          <tbody>{q.data?.map(t => (
            <tr key={t.key}><td>{t.label}<div className="text-[11px] text-t2">{t.key}</div></td>
              <td className="num"><input className="input w-28 text-right" type="number" step="any" min={0} aria-label={t.label} value={vals[t.key] ?? ''} onChange={e => setVals({ ...vals, [t.key]: e.target.value })} /></td>
              <td>{t.unit}</td><td className="text-xs text-t2">{t.updated_by} · {t.updated_at?.replace('T', ' ')} UTC</td></tr>))}</tbody>
        </table>
        <button className="btn btn-primary mt-3" disabled={save.isPending}>Save thresholds</button>
        {save.isError && <div className="mt-2"><ErrorState error={save.error} /></div>}
        {save.isSuccess && <p className="mt-2 text-sm text-good">Saved.</p>}
      </form>
    </Panel>
  )
}

function Locations() {
  const qc = useQueryClient()
  const locs = useLocations()
  const [code, setCode] = useState('D-KHORDHA')
  const loc = locs.data?.find(l => l.code === code)
  const [cap, setCap] = useState('')
  const [lat, setLat] = useState('')
  const [lon, setLon] = useState('')
  useEffect(() => { setCap(loc?.capacity_mw?.toString() ?? ''); setLat(loc?.coord_source === 'admin' ? String(loc.lat) : ''); setLon(loc?.coord_source === 'admin' ? String(loc.lon) : '') }, [loc])
  const save = useMutation({
    mutationFn: () => api(`/api/locations/${code}`, { method: 'PATCH', body: { ...(cap === '' ? { clear_capacity: true } : { capacity_mw: Number(cap) }), ...(lat && lon ? { lat: Number(lat), lon: Number(lon) } : {}) } }),
    onSuccess: () => { qc.invalidateQueries() },
  })
  const withCap = (locs.data ?? []).filter(l => l.capacity_mw)
  return (
    <Panel title="Capacity and coordinates" subtitle="The feeder data has no capacity and no coordinates. Enter them here; capacity turns on the 80% / 95% alerts and capacity colouring.">
      <div className="flex flex-col gap-3">
        <LocationSelect value={code} onChange={setCode} locations={locs.data ?? []} className="max-w-xl" />
        {loc && <p className="text-xs text-t2">{loc.n_feeders} feeders · {loc.mapping_note || 'no note'} · coordinates: {loc.coord_source}</p>}
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-sm">Capacity (MW)<input className="input ml-1 w-32" type="number" min={0} step="any" value={cap} onChange={e => setCap(e.target.value)} placeholder="not set" /></label>
          <label className="text-sm">Latitude<input className="input ml-1 w-28" type="number" step="any" value={lat} onChange={e => setLat(e.target.value)} placeholder="e.g. 20.30" /></label>
          <label className="text-sm">Longitude<input className="input ml-1 w-28" type="number" step="any" value={lon} onChange={e => setLon(e.target.value)} placeholder="e.g. 85.82" /></label>
          <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>Save</button>
        </div>
        {save.isError && <ErrorState error={save.error} />}
        {save.isSuccess && <p className="text-sm text-good">Saved. Run "Check rules now" on the Alerts page to apply capacity alerts.</p>}
        <p className="text-sm text-t2">{withCap.length ? `Capacity set for: ${withCap.map(l => `${l.name} (${fmtNum(l.capacity_mw)} MW)`).join(', ')}` : 'No capacity entered yet.'}</p>
      </div>
    </Panel>
  )
}

function Ops() {
  const steps = useQuery({ queryKey: ['steps'], queryFn: () => api<any[]>('/api/admin/steps') })
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api<any[]>('/api/admin/jobs'), refetchInterval: 3000 })
  const [jid, setJid] = useState<string | null>(null)
  const job = useQuery({ enabled: !!jid, queryKey: ['job', jid], queryFn: () => api<any>(`/api/admin/jobs/${jid}`), refetchInterval: q => (q.state.data?.status === 'running' ? 2000 : false) })
  const qc = useQueryClient()
  const run = useMutation({ mutationFn: (s: string) => api<any>(`/api/admin/run/${s}`, { method: 'POST' }), onSuccess: d => { setJid(d.id); qc.invalidateQueries({ queryKey: ['jobs'] }) } })
  useEffect(() => { if (job.data && job.data.status !== 'running') qc.invalidateQueries() }, [job.data?.status]) // eslint-disable-line
  return (<>
    <Panel title="Pipeline steps" subtitle="One job at a time. Training takes about 5 minutes; ingest about 4 minutes.">
      <ul className="flex flex-col gap-2">{steps.data?.map(s => (
        <li key={s.step} className="flex flex-wrap items-center gap-3"><button className="btn" onClick={() => run.mutate(s.step)} disabled={run.isPending || jobs.data?.some(j => j.status === 'running')}><Play size={14} /> {s.step}</button><span className="text-sm text-t2">{s.label}</span></li>))}
      </ul>
      {run.isError && <div className="mt-2"><ErrorState error={run.error} /></div>}
    </Panel>
    {jid && job.data && (
      <Panel title={`Job ${job.data.step}: ${job.data.status}`} subtitle={`Started ${job.data.started_at?.replace('T', ' ')} UTC by ${job.data.by}`}>
        <pre className="max-h-96 overflow-auto rounded bg-s2 p-3 text-xs" aria-live="polite">{job.data.log.join('\n') || 'Starting…'}</pre>
      </Panel>
    )}
    <Panel title="Recent jobs">
      <table className="data"><thead><tr><th>Step</th><th>Status</th><th>Started (UTC)</th><th>By</th><th></th></tr></thead>
        <tbody>{jobs.data?.map(j => <tr key={j.id}><td>{j.step}</td><td className={j.status === 'failed' ? 'text-crit' : j.status === 'done' ? 'text-good' : ''}>{j.status}</td>
          <td>{j.started_at?.replace('T', ' ')}</td><td>{j.by}</td><td><button className="btn btn-sm" onClick={() => setJid(j.id)}>Log</button></td></tr>)}</tbody></table>
    </Panel>
  </>)
}

function Audit() {
  const q = useQuery({ queryKey: ['audit'], queryFn: () => api<any[]>('/api/audit?limit=300') })
  return (
    <Panel title="Audit log" subtitle="Sign-ins, failed sign-ins, user changes, threshold changes, uploads, alert actions and jobs">
      {q.isLoading && <Skeleton h={300} />}
      <div className="max-h-[65vh] overflow-auto">
        <table className="data"><thead><tr><th>Time (UTC)</th><th>User</th><th>Action</th><th>Target</th><th>Detail</th><th>IP</th></tr></thead>
          <tbody>{q.data?.map(a => <tr key={a.id}><td className="whitespace-nowrap text-xs">{a.at?.replace('T', ' ')}</td><td className="text-xs">{a.user}</td>
            <td className={a.action.includes('fail') || a.action.includes('blocked') ? 'text-crit' : ''}>{a.action}</td><td className="text-xs">{a.target}</td>
            <td className="max-w-md truncate text-xs text-t2" title={JSON.stringify(a.detail)}>{Object.keys(a.detail ?? {}).length ? JSON.stringify(a.detail) : ''}</td><td className="text-xs">{a.ip}</td></tr>)}</tbody></table>
      </div>
    </Panel>
  )
}
