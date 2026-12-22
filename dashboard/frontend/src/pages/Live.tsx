import { useMutation, useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { api, qs } from '../api'
import { axes, Chart } from '../components/Chart'
import { ForecastChart } from '../components/ForecastChart'
import { EmptyState, ErrorState, Notice, Panel, Segmented, Skeleton } from '../components/ui'
import { fmtIST, fmtMW, fmtNum, fmtPct, fmtShort, toCSV, useTheme } from '../lib'
import { useAuth } from '../state'

/** The project's own weather-driven 15-minute model (load/load15.py), integrated as-is. */
export default function Live() {
  const [area, setArea] = useState<'tpcodl' | 'cuttack'>('tpcodl')
  const { can } = useAuth()
  const q = useQuery({ queryKey: ['live', area], queryFn: () => api<any>(`/api/live${qs({ area })}`) })
  const run = useMutation({ mutationFn: () => api('/api/admin/run/load15', { method: 'POST' }) })
  const theme = useTheme()
  const d = q.data
  const weather = useMemo(() => {
    if (!d?.available) return null
    const { axis, split, p } = axes(theme)
    return {
      grid: { left: 56, right: 16, top: 30, bottom: 30 }, legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => `${fmtNum(v, 1)} °C` },
      xAxis: { type: 'category', data: d.points.map((x: any) => x.t), ...axis, axisLabel: { ...axis.axisLabel, formatter: fmtShort } },
      yAxis: { type: 'value', name: '°C', scale: true, ...axis, ...split },
      series: [
        { name: 'Temperature', type: 'line', symbol: 'none', data: d.points.map((x: any) => x.temp), lineStyle: { width: 2, color: p.series[7] }, itemStyle: { color: p.series[7] } },
        { name: 'Feels like', type: 'line', symbol: 'none', data: d.points.map((x: any) => x.feels), lineStyle: { width: 1.5, type: 'dashed', color: p.series[3] }, itemStyle: { color: p.series[3] } },
      ],
    }
  }, [d, theme])
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-s1 p-2.5">
        <Segmented label="Area" value={area} onChange={setArea} options={[{ value: 'tpcodl', label: 'TPCODL' }, { value: 'cuttack', label: 'Cuttack circle' }]} />
        {can('admin') && <button className="btn" onClick={() => run.mutate()} disabled={run.isPending}>Run today's forecast (load15)</button>}
        {run.isSuccess && <span className="text-sm text-t2">Started: follow it on Administration → Operations.</span>}
        {run.isError && <span className="text-sm text-crit">{(run.error as Error).message}</span>}
      </div>
      {q.isLoading && <Skeleton h={360} />}
      {q.isError && <ErrorState error={q.error} />}
      {d && !d.available && <EmptyState title="No live forecast yet">{d.reason}</EmptyState>}
      {d?.available && (<>
        <Notice>{d.note}</Notice>
        <Panel title={`${d.label}: 15-minute forecast issued ${fmtIST(d.issued, { time: false })}`}
          subtitle={`${d.model}. Leave-one-month-out error: ${fmtPct(d.cv.mape)} per block, ${fmtPct(d.cv.winter_mape)} in winter, daily peak ${fmtPct(d.cv.peak_mape)}.`}
          provenance={{ source: `data/store/load15/${d.file}` }}
          actions={<button className="btn btn-sm" onClick={() => toCSV(d.points, d.file)}>CSV</button>}>
          <ForecastChart name={`live_${area}`} title="Live weather-driven load forecast" actual={[]} forecast={d.points.map((x: any) => ({ t: x.t, yhat: x.mw, p10: x.p10, p90: x.p90 }))} height={340} />
        </Panel>
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Panel title="Weather used (6-model mean)" subtitle="Separate chart, not a second axis on the load chart">
            {weather && <Chart option={weather} height={260} name={`live_weather_${area}`} ariaLabel="Temperature forecast" />}
          </Panel>
          <Panel title="Daily summary">
            <table className="data">
              <thead><tr><th>Date</th><th className="num">Low</th><th className="num">Mean</th><th className="num">Peak</th><th>Peak at</th><th className="num">Energy (MU)</th></tr></thead>
              <tbody>{d.daily.map((r: any) => (
                <tr key={r.date}><td>{fmtIST(r.date, { time: false })}</td><td className="num">{fmtMW(r.low)}</td><td className="num">{fmtMW(r.mean)}</td>
                  <td className="num font-semibold">{fmtMW(r.peak)}</td><td>{fmtShort(r.peak_at)}</td><td className="num">{fmtNum(r.energy_mu, 2)}</td></tr>))}</tbody>
            </table>
          </Panel>
        </div>
      </>)}
    </div>
  )
}
