import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Upload as UploadIcon } from 'lucide-react'
import { useState } from 'react'
import { api } from '../api'
import { ErrorState, Kpi, Notice, Panel } from '../components/ui'
import { fmtIST, fmtNum } from '../lib'

export default function Upload() {
  const qc = useQueryClient()
  const schema = useQuery({ queryKey: ['upload-schema'], queryFn: () => api<any>('/api/upload/schema') })
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const preview = useMutation({ mutationFn: () => { const fd = new FormData(); fd.append('file', file!); return api<any>('/api/upload/preview', { form: fd }) } })
  const commit = useMutation({
    mutationFn: () => api<any>('/api/upload/commit', { body: { token: preview.data.token, name } }),
    onSuccess: () => { qc.invalidateQueries(); },
  })
  const p = preview.data
  return (
    <div className="mx-auto flex max-w-[1300px] flex-col gap-4">
      <Panel title="Upload load data (CSV or Excel)" subtitle="The file is checked first; nothing is saved until you confirm. The original file is kept unchanged.">
        {schema.data && (
          <div className="mb-3 grid gap-2 text-sm md:grid-cols-2">
            <div><b>Required columns</b><ul className="list-disc pl-5 text-t2">{Object.entries(schema.data.required).map(([k, v]) => <li key={k}><code>{k}</code>: {v as string}</li>)}</ul></div>
            <div><b>Optional columns</b><ul className="list-disc pl-5 text-t2">{Object.entries(schema.data.optional).map(([k, v]) => <li key={k}><code>{k}</code>: {v as string}</li>)}</ul>
              <p className="mt-1 text-xs text-t2">Interval: {schema.data.interval}. Time: {schema.data.time_zone}. Location: a code such as D-KHORDHA or a name.</p></div>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <input type="file" accept=".csv,.xlsx,.xls" aria-label="Choose file" className="input" onChange={e => { setFile(e.target.files?.[0] ?? null); preview.reset(); commit.reset() }} />
          <button className="btn btn-primary" disabled={!file || preview.isPending} onClick={() => preview.mutate()}><UploadIcon size={15} /> {preview.isPending ? 'Checking…' : 'Check file'}</button>
        </div>
        {preview.isError && <div className="mt-3"><ErrorState error={preview.error} /></div>}
      </Panel>
      {p && !p.ok && <Notice tone="critical">{p.errors.join(' ')}</Notice>}
      {p?.ok && (<>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Kpi label="Rows in file" value={fmtNum(p.rows_total)} />
          <Kpi label="Accepted" value={fmtNum(p.rows_accepted)} />
          <Kpi label="Rejected" value={fmtNum(p.rows_rejected)} sub="never used" />
          <Kpi label="Corrected" value={fmtNum(p.rows_corrected)} sub="spikes replaced, marked estimated" />
        </div>
        {p.errors.map((e: string, i: number) => <Notice key={i} tone="warning">{e}</Notice>)}
        {Object.keys(p.reasons).length > 0 && (
          <Panel title="Why rows were rejected or corrected">
            <ul className="text-sm">{Object.entries(p.reasons).map(([k, v]) => <li key={k} className="flex justify-between border-b border-line py-1"><span>{k}</span><b className="tabular">{fmtNum(v as number)}</b></li>)}</ul>
          </Panel>
        )}
        <Panel title="Preview (first 20 rows)" subtitle="The first column shows the check result for each row">
          <div className="overflow-x-auto">
            <table className="data">
              <thead><tr>{p.preview_columns.map((c: string) => <th key={c}>{c === '_check' ? 'Check' : c}</th>)}</tr></thead>
              <tbody>{p.preview.map((r: any[], i: number) => (
                <tr key={i}>{r.map((v, j) => <td key={j} className={j === 0 ? (v === 'OK' ? 'text-good' : 'text-crit') : ''}>{v === null ? '—' : String(v)}</td>)}</tr>))}</tbody>
            </table>
          </div>
        </Panel>
        <Panel title="Accepted rows by location">
          <table className="data"><thead><tr><th>Location</th><th className="num">Rows</th><th>From</th><th>To</th></tr></thead>
            <tbody>{p.locations.map((l: any) => <tr key={l.location}><td>{l.location}</td><td className="num">{fmtNum(l.rows)}</td><td>{fmtIST(l.start)}</td><td>{fmtIST(l.end)}</td></tr>)}</tbody></table>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <input className="input" placeholder="Dataset name (optional)" value={name} onChange={e => setName(e.target.value)} maxLength={200} aria-label="Dataset name" />
            <button className="btn btn-primary" disabled={!p.rows_accepted || commit.isPending || commit.isSuccess} onClick={() => commit.mutate()}>{commit.isPending ? 'Saving…' : `Save ${fmtNum(p.rows_accepted)} accepted rows`}</button>
          </div>
          {commit.isError && <div className="mt-2"><ErrorState error={commit.error} /></div>}
          {commit.data && <div className="mt-2"><Notice tone={commit.data.status === 'rejected' ? 'critical' : 'info'}>Dataset #{commit.data.dataset_id}: {commit.data.status.replace('_', ' ')}. {commit.data.message}</Notice></div>}
        </Panel>
      </>)}
    </div>
  )
}
