import { useQuery } from '@tanstack/react-query'
import { CheckCircle2, XCircle } from 'lucide-react'
import { useMemo, useState } from 'react'
import { api, qs } from '../api'
import { axes, Chart } from '../components/Chart'
import { FilterBar } from '../components/FilterBar'
import { ForecastChart } from '../components/ForecastChart'
import { EmptyState, ErrorState, Notice, Panel, Segmented, Skeleton } from '../components/ui'
import { fmtNum, fmtPct, MODEL_LABEL, MODELS, toCSV, useTheme } from '../lib'
import { useFilters, useMeta } from '../state'

export default function Forecast() {
  const f = useFilters()
  const q = useQuery({ queryKey: ['forecast', f.location, f.horizon, 7], queryFn: () => api<any>(`/api/forecast${qs({ location: f.location, horizon: f.horizon, history_days: 7 })}`) })
  const [show, setShow] = useState<string[]>([])
  const d = q.data
  const models: string[] = d?.forecast?.[0] ? MODELS.filter(m => d.forecast.some((x: any) => x[m] !== null && x[m] !== undefined)) : []
  const extra = useMemo(() => (d ? show.map(m => ({ name: MODEL_LABEL[m], slot: 2 + MODELS.indexOf(m), data: d.forecast.map((p: any) => ({ t: p.t, v: p[m] })) })) : []), [d, show])
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <FilterBar dates={false} />
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {q.isLoading && <Skeleton h={360} />}
      {d && (<>
        {d.best && !d.baseline_beaten && (
          <Notice tone="warning">{d.any_model_beats_baseline
            ? <>The model chosen on the validation month does <b>not</b> beat the seasonal-naive baseline on the test months for this location.</>
            : <><b>No model beats the seasonal-naive baseline</b> for this location on the test months. The baseline is the honest forecast here.</>}</Notice>
        )}
        <Panel title="Forecast with prediction range" subtitle="Last 7 days of actual load, then the forecast. Add the other models to compare."
          provenance={d.provenance}
          actions={<>
            {models.map(m => (
              <label key={m} className="flex items-center gap-1 text-xs text-t2">
                <input type="checkbox" checked={show.includes(m)} onChange={e => setShow(s => e.target.checked ? [...s, m] : s.filter(x => x !== m))} />{MODEL_LABEL[m]}
              </label>
            ))}
            <a className="btn btn-sm" href={`/api/forecast.csv${qs({ location: f.location, horizon: f.horizon })}`}>CSV</a>
          </>}>
          {d.forecast.length ? <ForecastChart name={`forecast_${f.location}_${f.horizon}`} title="Forecast with range" actual={d.history} forecast={d.forecast} extra={extra} height={360} />
            : <EmptyState title="No forecast for this location">Not enough clean data in the training, validation or test months.</EmptyState>}
        </Panel>
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <Panel title="Back-test: actual vs forecast (test months)" subtitle="Aug–Sep 2026, never used for training or model choice. Model refit on train + validation."
            provenance={d.provenance}
            actions={<button className="btn btn-sm" onClick={() => toCSV(d.backtest, `backtest_${f.location}_${f.horizon}.csv`)}>CSV</button>}>
            {d.backtest.length ? <ForecastChart name={`backtest_${f.location}`} title="Back-test actual vs forecast" actual={d.backtest.map((b: any) => ({ t: b.t, mw: b.y, est: b.est }))}
              forecast={d.backtest.map((b: any) => ({ t: b.t, yhat: b.best, p10: b.p10, p90: b.p90 }))} height={320} /> : <EmptyState title="No back-test" />}
          </Panel>
          <Panel title="Scores for this location" subtitle="Test months; the model is chosen on the validation month (Jul 2026)" provenance={d.provenance}>
            <ScoresTable scores={d.scores} />
          </Panel>
        </div>
      </>)}
      <AllLocations />
      <Method />
    </div>
  )
}

function ScoresTable({ scores }: { scores: any[] }) {
  const order = MODELS
  const rows = [...scores].sort((a, b) => order.indexOf(a.model) - order.indexOf(b.model))
  return (
    <table className="data">
      <thead><tr><th>Model</th><th className="num">MAE (MW)</th><th className="num">RMSE (MW)</th><th className="num">MAPE</th><th>Validation</th><th>Beats baseline</th></tr></thead>
      <tbody>
        {rows.map(s => (
          <tr key={s.model} className={s.is_best ? 'font-semibold' : ''}>
            <td>{MODEL_LABEL[s.model] ?? s.model}{s.is_best && <span className="ml-1 rounded bg-accent/20 px-1 text-[11px] text-accent">chosen</span>}</td>
            <td className="num">{fmtNum(s.mae, 1)}</td><td className="num">{fmtNum(s.rmse, 1)}</td><td className="num">{fmtPct(s.mape)}</td>
            <td className="text-xs text-t2">{s.note?.replace('validation ', '')}</td>
            <td>{s.model === 'naive' ? <span className="text-xs text-t2">baseline</span> : s.beats_baseline
              ? <span className="inline-flex items-center gap-1 text-good"><CheckCircle2 size={14} /> Yes</span>
              : <span className="inline-flex items-center gap-1 text-crit"><XCircle size={14} /> No</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function AllLocations() {
  const f = useFilters()
  const theme = useTheme()
  const [level, setLevel] = useState('district')
  const [metric, setMetric] = useState<'mape' | 'mae' | 'rmse'>('mape')
  const q = useQuery({ queryKey: ['models', f.horizon, level], queryFn: () => api<any>(`/api/models${qs({ horizon: f.horizon, level })}`) })
  const option = useMemo(() => {
    if (!q.data) return null
    const { axis, split, p } = axes(theme)
    const locs: string[] = Array.from(new Set<string>(q.data.rows.map((r: any) => r.name)))
    const models = MODELS.filter(m => q.data.rows.some((r: any) => r.model === m))
    return {
      grid: { left: 56, right: 16, top: 40, bottom: 80 },
      legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: number) => (v === null ? '—' : `${fmtNum(v, 1)}${metric === 'mape' ? '%' : ' MW'}`) },
      xAxis: { type: 'category', data: locs, ...axis, axisLabel: { ...axis.axisLabel, rotate: 35, interval: 0 } },
      yAxis: { type: 'value', name: metric === 'mape' ? 'MAPE %' : `${metric.toUpperCase()} MW`, min: 0, ...axis, ...split },
      series: models.map((m, i) => ({
        name: MODEL_LABEL[m], type: 'bar', barGap: '10%', itemStyle: { color: p.series[i], borderRadius: [4, 4, 0, 0] },
        data: locs.map(n => q.data.rows.find((r: any) => r.name === n && r.model === m)?.[metric] ?? null),
      })),
    }
  }, [q.data, theme, metric])
  return (
    <Panel title="Model comparison across locations" subtitle={`Test-month error for every model (${f.horizon === '24h' ? '24-hour' : '7-day'} horizon). Lower is better.`}
      provenance={q.data?.provenance}
      actions={<>
        <Segmented label="Level" value={level} onChange={setLevel} options={[{ value: 'district', label: 'Districts' }, { value: 'division', label: 'Divisions' }, { value: 'tpcodl', label: 'TPCODL' }]} />
        <Segmented label="Metric" value={metric} onChange={setMetric} options={[{ value: 'mape', label: 'MAPE' }, { value: 'mae', label: 'MAE' }, { value: 'rmse', label: 'RMSE' }]} />
        {q.data && <button className="btn btn-sm" onClick={() => toCSV(q.data.rows, `models_${level}_${f.horizon}.csv`)}>CSV</button>}
      </>}>
      {q.isLoading && <Skeleton h={300} />}
      {q.isError && <ErrorState error={q.error} />}
      {q.data && (<>
        {q.data.chosen_model_worse_than_baseline.length > 0 && (
          <div className="mb-2"><Notice tone="warning">At {q.data.chosen_model_worse_than_baseline.length} location(s) the chosen model is worse than the baseline on the test months: {
            q.data.rows.filter((r: any) => r.is_best && q.data.chosen_model_worse_than_baseline.includes(r.location)).map((r: any) => r.name).join(', ')}.</Notice></div>
        )}
        {q.data.no_model_beats_baseline.length > 0 && (
          <div className="mb-2"><Notice tone="critical">No model beats the baseline at: {Array.from(new Set(q.data.rows.filter((r: any) => q.data.no_model_beats_baseline.includes(r.location)).map((r: any) => r.name))).join(', ')}.</Notice></div>
        )}
        {option && <Chart option={option} height={340} name={`model_comparison_${level}`} ariaLabel="Model error by location" />}
      </>)}
    </Panel>
  )
}

function Method() {
  const m = useMeta().data?.forecast
  if (!m?.engine) return null
  return (
    <Panel title="How the forecast is made">
      <div className="grid gap-4 text-sm md:grid-cols-2">
        <ul className="list-disc space-y-1 pl-5 text-t2">
          <li><b className="text-t1">Models:</b> seasonal naive (same block last week), ridge regression, tuned gradient boosting ({m.engine}) and an ensemble (average of ridge and boosting). The one with the lowest validation MAPE is used for each location; substations use their division's forecast × usual share.</li>
          <li><b className="text-t1">Tuning:</b> settings chosen on rolling months May–Jul 2026 inside the training data; the Aug–Sep test months were never used for tuning.</li>
          <li><b className="text-t1">Split by time:</b> train up to 30 Jun 2026, choose model on Jul 2026, report on Aug–Sep 2026, then refit on all data.</li>
          <li><b className="text-t1">No leakage:</b> every past-load feature is at least one horizon old (24 h model: ≥ 1 day; 7-day model: ≥ 7 days).</li>
        </ul>
        <ul className="list-disc space-y-1 pl-5 text-t2">
          <li><b className="text-t1">Features:</b> block of day, weekday, holidays, festival-night lighting days, the 3-day Raja rest, day of year (season), weather with cooling and heating terms, past load, rolling averages, same-block spread and trend.</li>
          {m.outages && <li><b className="text-t1">Outages:</b> {m.outages}: they are supply interruptions, not demand.</li>}
          <li><b className="text-t1">Weather:</b> {m.weather}.</li>
          <li><b className="text-t1">Range:</b> p10–p90 from validation and test errors by hour of day. Last run {m.run_at}, origin {m.origin?.replace('T', ' ')} IST.</li>
        </ul>
      </div>
    </Panel>
  )
}
