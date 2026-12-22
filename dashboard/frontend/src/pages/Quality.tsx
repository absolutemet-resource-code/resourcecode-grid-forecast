import { useQuery } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { api, qs } from '../api'
import { ErrorState, Kpi, Notice, Panel, QualityBadge, Segmented, Skeleton } from '../components/ui'
import { fmtIST, fmtNum, fmtPct, toCSV } from '../lib'

export default function Quality() {
  const [level, setLevel] = useState('district')
  const [ds, setDs] = useState<number | ''>('')
  const sets = useQuery({ queryKey: ['datasets'], queryFn: () => api<any[]>('/api/datasets') })
  const q = useQuery({ queryKey: ['quality', ds, level], queryFn: () => api<any>(`/api/quality${qs({ dataset_id: ds, level: ds ? undefined : level })}`) })
  const d = q.data?.dataset
  const [open, setOpen] = useState<string | null>(null)
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-s1 p-2.5">
        <select className="input" aria-label="Dataset" value={ds} onChange={e => setDs(e.target.value ? Number(e.target.value) : '')}>
          <option value="">Base data: TPCODL feeder load survey</option>
          {(sets.data ?? []).filter(s => s.kind === 'upload').map(s => <option key={s.id} value={s.id}>Upload #{s.id}: {s.name}</option>)}
        </select>
        {!ds && <Segmented label="Level" value={level} onChange={setLevel} options={[{ value: 'tpcodl', label: 'TPCODL' }, { value: 'district', label: 'Districts' }, { value: 'division', label: 'Divisions' }, { value: 'substation', label: 'Substations' }]} />}
        {q.data && <button className="btn" onClick={() => toCSV(q.data.rows.map((r: any) => ({ ...r, reasons: JSON.stringify(r.reasons) })), 'data_quality.csv')}>CSV</button>}
      </div>
      {q.isLoading && <Skeleton h={300} />}
      {q.isError && <ErrorState error={q.error} />}
      {d && (<>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Kpi label="Dataset status" value={<QualityBadge status={d.status} />} sub={d.source} />
          <Kpi label="Rows checked" value={fmtNum(d.rows_total)} sub={`${fmtIST(d.start)} – ${fmtIST(d.end)}`} />
          <Kpi label="Rows rejected" value={fmtNum(d.rows_rejected)} sub={`${fmtPct(100 * d.rows_rejected / Math.max(d.rows_total, 1), 3)} of rows; never used`} />
          <Kpi label="Locations" value={`${q.data.counts.valid} / ${q.data.counts.needs_review} / ${q.data.counts.rejected}`} sub="Valid / Needs review / Rejected (this level)" />
        </div>
        <Notice>The original files are never changed; cleaned data is stored separately. % complete = share of 15-minute blocks with at least 85% of the usual feeder load reporting. Missing feeders are filled in from each feeder's usual share; blocks with less than 85% of the usual load reporting are <b>estimated</b> and shown dashed or marked in charts. Rejected locations are left out of charts and training; Needs review shows a warning badge.</Notice>
        {d.summary?.rules && (
          <details className="rounded-xl border border-line bg-s1 p-3 text-sm"><summary className="cursor-pointer font-medium">Validation rules</summary>
            <ul className="mt-2 grid list-disc gap-1 pl-5 text-t2 md:grid-cols-2">
              <li>Required columns and types; timestamps on the 15-minute grid</li><li>Duplicates (same meter and time) removed</li>
              <li>Negative load rejected; above {d.summary.rules.feeder_max_mw} MW per feeder = impossible</li>
              <li>Spikes above {d.summary.rules.spike_factor}× the feeder's usual 95th percentile removed and estimated</li>
              <li>Phase voltage outside {d.summary.rules.phase_v_range?.join('–')} V removed</li><li>Unknown meters rejected ({fmtNum(d.summary.unknown_meter_rows)} rows)</li>
              <li>Valid ≥ {d.summary.rules.status_valid_pct}% complete; Rejected below {d.summary.rules.status_review_pct}%</li><li>Built {d.summary.built_at}</li>
            </ul>
          </details>
        )}
        <Panel title="Quality report per location" subtitle="Click a row for the reasons">
          <div className="max-h-[60vh] overflow-auto">
            <table className="data">
              <thead><tr><th>Location</th><th>Status</th><th className="num">% complete</th><th className="num">Rows</th><th className="num">Rejected</th><th className="num">Corrected / estimated</th><th>From</th><th>To</th></tr></thead>
              <tbody>
                {q.data.rows.map((r: any) => (<Fragment key={r.location}>
                  <tr className="cursor-pointer hover:bg-s2" onClick={() => setOpen(open === r.location ? null : r.location)} aria-expanded={open === r.location}>
                    <td>{r.name}<div className="text-[11px] text-t2">{r.location}</div></td><td><QualityBadge status={r.status} /></td>
                    <td className="num">{fmtPct(r.pct_complete)}</td><td className="num">{fmtNum(r.rows_total)}</td><td className="num">{fmtNum(r.rows_rejected)}</td>
                    <td className="num">{fmtNum(r.rows_corrected)}</td><td className="text-xs">{fmtIST(r.start, { time: false })}</td><td className="text-xs">{fmtIST(r.end, { time: false })}</td>
                  </tr>
                  {open === r.location && <tr><td colSpan={8} className="bg-s2">
                    <ul className="grid gap-1 text-xs md:grid-cols-2">{Object.entries(r.reasons ?? {}).map(([k, v]) => <li key={k}><span className="text-t2">{k}:</span> <b>{fmtNum(v as number, k.includes('%') ? 1 : 0)}</b></li>)}</ul>
                  </td></tr>}
                </Fragment>))}
              </tbody>
            </table>
          </div>
        </Panel>
      </>)}
    </div>
  )
}
