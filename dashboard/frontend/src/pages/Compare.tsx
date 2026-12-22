import { useMutation } from '@tanstack/react-query'
import 'echarts-gl'
import { ArrowDownUp, FileSpreadsheet, FileText, Plus, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { download } from '../api'
import { api } from '../api'
import { axes, Chart } from '../components/Chart'
import { Heatmap } from '../components/Heatmap'
import { ErrorState, LocationSelect, Notice, Panel, QualityBadge, Segmented } from '../components/ui'
import { addDays, fmtIST, fmtNum, hasWebGL, MODEL_LABEL, MODELS, palette, useMedia, useTheme } from '../lib'
import { useFilters, useLocations, useMeta } from '../state'

type Kind = 'locations' | 'periods' | 'models' | 'avf'
interface Row { location: string; start: string; source: string }
const SOURCES = [{ value: 'actual', label: 'Actual' }, { value: 'forecast', label: 'Forecast (chosen model)' },
  ...MODELS.filter(m => m !== 'share').map(m => ({ value: m, label: MODEL_LABEL[m] }))]

export default function Compare() {
  const f = useFilters()
  const locs = useLocations().data ?? []
  const meta = useMeta().data
  const theme = useTheme()
  const [kind, setKind] = useState<Kind>('locations')
  const [days, setDays] = useState(14)
  const [view, setView] = useState<'weekday' | 'date'>('weekday')
  const [rows, setRows] = useState<Row[]>([
    { location: 'D-KHORDHA', start: '2026-09-01', source: 'actual' },
    { location: 'D-CUTTACK', start: '2026-09-01', source: 'actual' },
  ])
  const [sel, setSel] = useState<number | null>(null)
  const [sort, setSort] = useState<{ k: string; asc: boolean } | null>(null)
  const items = rows.map(r => ({ location: r.location, start: r.start, end: addDays(r.start, days - 1), source: r.source }))
  const run = useMutation({ mutationFn: () => api<any>('/api/compare/sheet', { body: { items, view, horizon: f.horizon } }) })
  const exp = useMutation({ mutationFn: (fmt: 'xlsx' | 'pdf') => download(`/api/compare/sheet/export?format=${fmt}`, { items, view, horizon: f.horizon }, `comparison.${fmt}`) })

  const template = (k: Kind) => {
    setKind(k)
    const loc = f.location
    if (k === 'locations') setRows([{ location: 'D-KHORDHA', start: '2026-09-01', source: 'actual' }, { location: 'D-CUTTACK', start: '2026-09-01', source: 'actual' }])
    if (k === 'periods') setRows([{ location: loc, start: '2026-08-01', source: 'actual' }, { location: loc, start: '2026-09-01', source: 'actual' }])
    if (k === 'models') setRows(['naive', 'gbm', 'ensemble'].map(s => ({ location: loc, start: '2026-08-01', source: s })))
    if (k === 'avf') setRows([{ location: loc, start: '2026-08-01', source: 'actual' }, { location: loc, start: '2026-08-01', source: 'forecast' }])
  }
  const d = run.data
  const table = useMemo(() => {
    if (!d) return []
    const t = d.table.map((r: any, i: number) => ({ ...r, _i: i }))
    if (sort) t.sort((a: any, b: any) => ((a[sort.k] ?? -Infinity) > (b[sort.k] ?? -Infinity) ? 1 : -1) * (sort.asc ? 1 : -1))
    return t
  }, [d, sort])
  const cols = Math.min(d?.items.length ?? 2, 4)
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <Panel title="Comparison sheet" subtitle="Compare 2 to 4 items. Every item uses the same period length and the same 15-minute data.">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Segmented label="What to compare" value={kind} onChange={template} options={[
            { value: 'locations', label: 'Locations' }, { value: 'periods', label: 'Date ranges' }, { value: 'models', label: 'Models' }, { value: 'avf', label: 'Actual vs forecast' }]} />
          <label className="flex items-center gap-1 text-sm text-t2">Length
            <input type="number" min={1} max={90} value={days} onChange={e => setDays(Math.max(1, Math.min(90, Number(e.target.value) || 1)))} className="input w-20" /> days</label>
          <Segmented label="Heat-map columns" value={view} onChange={setView} options={[{ value: 'weekday', label: 'Weekday' }, { value: 'date', label: 'Date' }]} />
        </div>
        {(kind === 'models' || kind === 'avf') && <div className="mb-2"><Notice>Model values exist for the test months (1 Aug – 30 Sep 2026) and the forecast window after {fmtIST(meta?.latest)}.</Notice></div>}
        <div className="flex flex-col gap-2">
          {rows.map((r, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <span className="w-6 text-sm font-semibold text-t2">{String.fromCharCode(65 + i)}</span>
              <LocationSelect value={r.location} locations={locs} levels={['tpcodl', 'district', 'division', 'substation']} className="min-w-[260px] flex-1"
                onChange={v => setRows(rs => rs.map((x, j) => (j === i ? { ...x, location: v } : x)))} />
              <input type="date" className="input" aria-label={`Start date of item ${i + 1}`} value={r.start} onChange={e => setRows(rs => rs.map((x, j) => (j === i ? { ...x, start: e.target.value } : x)))} />
              <span className="text-xs text-t2">to {addDays(r.start, days - 1)}</span>
              <select className="input" aria-label={`Source of item ${i + 1}`} value={r.source} onChange={e => setRows(rs => rs.map((x, j) => (j === i ? { ...x, source: e.target.value } : x)))}>
                {SOURCES.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
              </select>
              <button className="btn btn-sm" aria-label={`Remove item ${i + 1}`} disabled={rows.length <= 2} onClick={() => setRows(rs => rs.filter((_, j) => j !== i))}><Trash2 size={14} /></button>
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-sm" disabled={rows.length >= 4} onClick={() => setRows(rs => [...rs, { ...rs[rs.length - 1] }])}><Plus size={14} /> Add item</button>
            <button className="btn btn-primary" onClick={() => run.mutate()} disabled={run.isPending}>{run.isPending ? 'Comparing…' : 'Compare'}</button>
            {d && <>
              <button className="btn" onClick={() => exp.mutate('xlsx')} disabled={exp.isPending}><FileSpreadsheet size={16} /> Excel</button>
              <button className="btn" onClick={() => exp.mutate('pdf')} disabled={exp.isPending}><FileText size={16} /> PDF</button>
            </>}
          </div>
        </div>
        {run.isError && <div className="mt-3"><ErrorState error={run.error} /></div>}
        {exp.isError && <div className="mt-3"><ErrorState error={exp.error} /></div>}
      </Panel>

      {d && (<>
        {d.warnings.map((w: string, i: number) => <Notice key={i} tone="warning">{w}</Notice>)}
        <Panel title="Heat maps (one shared colour scale)" subtitle={`${fmtNum(d.scale.min, 0)} – ${fmtNum(d.scale.max, 0)} MW for every item, so colours can be compared directly`} provenance={d.provenance}>
          <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(auto-fit, minmax(${cols > 2 ? 280 : 360}px, 1fr))` }}>
            {d.items.map((it: any, i: number) => (
              <div key={i} className={`rounded-lg border p-2 ${sel === i ? 'border-accent ring-2 ring-accent' : 'border-line'}`}>
                <div className="mb-1 flex items-center justify-between gap-2 text-sm"><b className="truncate">{String.fromCharCode(65 + i)}. {it.label}</b><QualityBadge status={it.quality} /></div>
                <Heatmap m={it.matrix} min={d.scale.min} max={d.scale.max} name={`compare_${i}`} title={it.label} height={320} />
              </div>
            ))}
          </div>
        </Panel>
        <Panel title="Difference heat maps (A minus each item)" subtitle="Blue: A is lower; red: A is higher; grey = no difference. Centred on zero." provenance={d.provenance}>
          <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))' }}>
            {d.diffs.map((m: any, i: number) => (
              <div key={i} className="rounded-lg border border-line p-2">
                <div className="mb-1 truncate text-sm font-semibold">{m.label}</div>
                <Heatmap m={m} diverging min={d.diff_scale.min} max={d.diff_scale.max} name={`difference_${i}`} title={m.label} height={320} />
              </div>
            ))}
          </div>
        </Panel>
        <Panel title="Comparison table" subtitle="Click a row to highlight that item in the heat maps and the profile chart. Click a header to sort." provenance={d.provenance}>
          <SheetTable rows={table} sel={sel} setSel={setSel} sort={sort} setSort={setSort} theme={theme} />
        </Panel>
        <Profile items={d.items} sel={sel} />
      </>)}
    </div>
  )
}

const TCOLS: { k: string; label: string; num?: boolean; unit?: string; heat?: 'seq' | 'div' }[] = [
  { k: 'location', label: 'Location' }, { k: 'period', label: 'Period' },
  { k: 'avg_mw', label: 'Average load', num: true, unit: 'MW', heat: 'seq' }, { k: 'peak_mw', label: 'Peak load', num: true, unit: 'MW', heat: 'seq' },
  { k: 'peak_time', label: 'Peak time' }, { k: 'min_mw', label: 'Minimum load', num: true, unit: 'MW', heat: 'seq' },
  { k: 'load_factor_pct', label: 'Load factor %', num: true, heat: 'seq' }, { k: 'capacity_used_pct', label: 'Capacity used %', num: true, heat: 'seq' },
  { k: 'mape_pct', label: 'Forecast MAPE %', num: true, heat: 'seq' }, { k: 'diff_mw', label: 'Difference MW', num: true, heat: 'div' },
  { k: 'diff_pct', label: 'Difference %', num: true, heat: 'div' },
]

function SheetTable({ rows, sel, setSel, sort, setSort, theme }: any) {
  const p = palette(theme)
  const range = (k: string) => { const v = rows.map((r: any) => r[k]).filter((x: any) => x !== null && x !== undefined); return v.length ? [Math.min(...v), Math.max(...v)] : [0, 1] }
  // light tints only, so the numbers stay readable on top
  const bg = (k: string, v: number | null, heat?: string) => {
    if (v === null || v === undefined || !heat) return undefined
    if (heat === 'div') {
      const m = Math.max(...rows.map((r: any) => Math.abs(r[k] ?? 0)), 1e-9)
      const t = Math.min(Math.abs(v) / m, 1)
      return `${v < 0 ? p.diverging[0] : p.diverging[4]}${Math.round(t * 0x66).toString(16).padStart(2, '0')}`
    }
    const [lo, hi] = range(k)
    const t = hi === lo ? 0.5 : (v - lo) / (hi - lo)
    return `${theme === 'dark' ? '#338ced' : '#257de0'}${Math.round(18 + t * 80).toString(16).padStart(2, '0')}`
  }
  return (
    <div className="overflow-x-auto">
      <table className="data">
        <thead><tr><th>Item</th>{TCOLS.map(c => (
          <th key={c.k} className={c.num ? 'num' : ''}>
            <button className="inline-flex items-center gap-1" onClick={() => setSort({ k: c.k, asc: sort?.k === c.k ? !sort.asc : true })}>
              {c.label}{c.unit && ` (${c.unit})`}<ArrowDownUp size={11} aria-hidden /></button>
          </th>))}</tr></thead>
        <tbody>
          {rows.map((r: any) => (
            <tr key={r._i} onClick={() => setSel(sel === r._i ? null : r._i)} className={`cursor-pointer ${sel === r._i ? 'outline outline-2 outline-accent' : 'hover:bg-s2'}`} aria-selected={sel === r._i}>
              <td className="font-semibold">{String.fromCharCode(65 + r._i)}</td>
              {TCOLS.map(c => (
                <td key={c.k} className={c.num ? 'num' : 'text-xs'} style={{ background: bg(c.k, r[c.k], c.heat) }}
                  title={c.k === 'mape_pct' ? r.mape_note : undefined}>
                  {c.k === 'peak_time' ? fmtIST(r[c.k]) : c.num ? (r[c.k] === null || r[c.k] === undefined ? '—' : (c.heat === 'div' && r[c.k] > 0 ? '+' : '') + fmtNum(r[c.k], 1)) : r[c.k]}
                  {c.k === 'location' && <div className="text-[11px] text-t2">{r.source}</div>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-t2">Load factor = average ÷ peak × 100. Difference is the average load against item A. Forecast MAPE for an actual item is the chosen model's test-month error; for a forecast item it is measured against actual load in that period.</p>
    </div>
  )
}

/** Average daily profile of every item; 2D lines or 3D bars (X hour, Y item, Z MW). The selected row is emphasised. */
function Profile({ items, sel }: { items: any[]; sel: number | null }) {
  const theme = useTheme()
  const mobile = useMedia('(max-width: 768px)')
  const gl = hasWebGL()
  const [dim, setDim] = useState<'2d' | '3d'>('2d')
  const option = useMemo(() => {
    const { axis, split, p } = axes(theme)
    const prof = items.map(it => it.matrix.values.map((row: (number | null)[]) => { const v = row.filter((x): x is number => x !== null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null }))
    const col = (i: number) => (sel === null || sel === i ? p.series[i] : `${p.series[i]}40`)
    if (dim === '2d' || mobile || !gl) {
      return {
        grid: { left: 56, right: 16, top: 52, bottom: 36 }, legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
        tooltip: { trigger: 'axis', valueFormatter: (v: number) => `${fmtNum(v, 1)} MW` },
        xAxis: { type: 'category', data: Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, '0')}:00`), ...axis },
        yAxis: { type: 'value', name: 'MW', min: 0, ...axis, ...split },
        series: items.map((it, i) => ({ name: `${String.fromCharCode(65 + i)}. ${it.label}`, type: 'line', symbol: 'none', data: prof[i],
          lineStyle: { width: sel === i ? 3.5 : 2, color: col(i) }, itemStyle: { color: p.series[i] }, z: sel === i ? 5 : 2 })),
      }
    }
    const data: any[] = []
    prof.forEach((row: (number | null)[], i: number) => row.forEach((v, h) => v !== null && data.push({ value: [h, i, v], itemStyle: { color: col(i) } })))
    return {
      tooltip: { formatter: (pt: any) => `${items[pt.value[1]].label}<br/>${String(pt.value[0]).padStart(2, '0')}:00 IST: ${fmtNum(pt.value[2], 1)} MW` },
      xAxis3D: { type: 'value', name: 'Hour', min: 0, max: 23, axisLabel: { color: p.text2 }, nameTextStyle: { color: p.text2 } },
      yAxis3D: { type: 'category', name: 'Item', data: items.map((_, i) => String.fromCharCode(65 + i)), axisLabel: { color: p.text2 }, nameTextStyle: { color: p.text2 } },
      zAxis3D: { type: 'value', name: 'MW', min: 0, axisLabel: { color: p.text2 }, nameTextStyle: { color: p.text2 } },
      grid3D: { boxWidth: 140, boxDepth: 50, environment: 'none', viewControl: { alpha: 25, beta: 35 }, light: { main: { intensity: 1.1 }, ambient: { intensity: 0.5 } } },
      series: [{ type: 'bar3D', data, shading: 'lambert', barSize: 3 }],
    }
  }, [items, sel, theme, dim, mobile, gl])
  return (
    <Panel title="Average daily profile" subtitle="Mean MW for each hour over the period, same scale for all items"
      actions={gl && !mobile ? <Segmented label="2D or 3D" value={dim} onChange={setDim} options={[{ value: '2d', label: '2D' }, { value: '3d', label: '3D' }]} /> : undefined}>
      <Chart key={dim} option={option} height={340} name="comparison_profile" ariaLabel="Average daily profile of each compared item" />
    </Panel>
  )
}
