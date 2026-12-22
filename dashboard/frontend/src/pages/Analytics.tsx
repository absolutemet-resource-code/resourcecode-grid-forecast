import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { api, qs } from '../api'
import { axes, Chart } from '../components/Chart'
import { FilterBar } from '../components/FilterBar'
import { Heatmap } from '../components/Heatmap'
import { ErrorState, Panel, Segmented, Skeleton } from '../components/ui'
import { fmtNum, fmtShort, toCSV, useTheme } from '../lib'
import { endOfDay, useFilters } from '../state'

export default function Analytics() {
  const f = useFilters()
  const [mode, setMode] = useState<'weekday' | 'date'>('weekday')
  const hm = useQuery({ enabled: f.ready, queryKey: ['heatmap', f.location, f.start, f.end, mode],
    queryFn: () => api<any>(`/api/heatmap${qs({ location: f.location, start: f.start, end: endOfDay(f.end), mode })}`) })
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <FilterBar />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Panel title="Load by hour and day" subtitle="Average MW for each hour (IST). Grey = no data."
          provenance={hm.data?.provenance}
          actions={<>
            <Segmented label="Columns" value={mode} onChange={setMode} options={[{ value: 'weekday', label: 'Weekday' }, { value: 'date', label: 'Date' }]} />
            {hm.data && <button className="btn btn-sm" onClick={() => toCSV(hm.data.values.map((r: any[], h: number) => ({ hour: h, ...Object.fromEntries(hm.data.columns.map((c: string, i: number) => [c, r[i]])) })), `heatmap_${f.location}.csv`)}>CSV</button>}
          </>}>
          {hm.isLoading && <Skeleton h={360} />}
          {hm.isError && <ErrorState error={hm.error} />}
          {hm.data && <Heatmap m={hm.data} name={`heatmap_${f.location}`} title="Load heat map by hour and weekday" height={380} />}
        </Panel>
        <SeriesPanel />
      </div>
      <LocationBars />
    </div>
  )
}

function SeriesPanel() {
  const f = useFilters()
  const theme = useTheme()
  const [agg, setAgg] = useState<'15min' | '1h' | '1D'>('1h')
  const q = useQuery({ enabled: f.ready, queryKey: ['series', f.location, f.start, f.end, agg],
    queryFn: () => api<any>(`/api/series${qs({ location: f.location, start: f.start, end: endOfDay(f.end), agg })}`) })
  const option = useMemo(() => {
    if (!q.data) return null
    const { axis, split, p } = axes(theme)
    const pts = q.data.points
    const hasV = pts.some((x: any) => x.v_kv !== null)
    return {
      grid: [{ left: 56, right: 16, top: 30, height: hasV ? '48%' : '70%' }, ...(hasV ? [{ left: 56, right: 16, top: '68%', height: '18%' }] : [])],
      legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => fmtNum(v, 2) },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      xAxis: [{ type: 'category', data: pts.map((x: any) => x.t), ...axis, axisLabel: { ...axis.axisLabel, formatter: fmtShort } },
        ...(hasV ? [{ type: 'category', gridIndex: 1, data: pts.map((x: any) => x.t), ...axis, axisLabel: { show: false } }] : [])],
      yAxis: [{ type: 'value', name: 'Load MW', min: 0, ...axis, ...split },
        ...(hasV ? [{ type: 'value', gridIndex: 1, name: 'Voltage kV', scale: true, ...axis, ...split }] : [])],
      dataZoom: [{ type: 'inside', xAxisIndex: hasV ? [0, 1] : [0] }, { type: 'slider', xAxisIndex: hasV ? [0, 1] : [0], height: 16, bottom: 4 }],
      series: [
        { name: 'Load (MW)', type: 'line', symbol: 'none', data: pts.map((x: any) => x.mw), lineStyle: { width: 2, color: p.series[0] }, itemStyle: { color: p.series[0] } },
        { name: 'Estimated', type: 'scatter', symbolSize: 4, data: pts.map((x: any) => (x.est ? x.mw : null)), itemStyle: { color: p.series[3] } },
        ...(hasV ? [{ name: 'Voltage (kV)', type: 'line', symbol: 'none', xAxisIndex: 1, yAxisIndex: 1, data: pts.map((x: any) => x.v_kv), lineStyle: { width: 1.5, color: p.series[2] }, itemStyle: { color: p.series[2] } }] : []),
      ],
    }
  }, [q.data, theme])
  return (
    <Panel title="Load and voltage over time" subtitle="Separate panels, shared time axis. Estimated blocks are marked."
      provenance={q.data?.provenance}
      actions={<>
        <Segmented label="Interval" value={agg} onChange={setAgg} options={[{ value: '15min', label: '15 min' }, { value: '1h', label: 'Hourly' }, { value: '1D', label: 'Daily' }]} />
        <a className="btn btn-sm" href={`/api/series${qs({ location: f.location, start: f.start, end: endOfDay(f.end), agg, format: 'csv' })}`}>CSV</a>
      </>}>
      {q.isLoading && <Skeleton h={360} />}
      {q.isError && <ErrorState error={q.error} />}
      {option && <Chart option={option} height={380} name={`series_${f.location}`} ariaLabel="Load and voltage time series" />}
    </Panel>
  )
}

function LocationBars() {
  const f = useFilters()
  const theme = useTheme()
  const [level, setLevel] = useState('district')
  const q = useQuery({ enabled: f.ready, queryKey: ['cmp', level, f.start, f.end, f.horizon],
    queryFn: () => api<any>(`/api/compare/locations${qs({ level, start: f.start, end: endOfDay(f.end), horizon: f.horizon })}`) })
  const option = useMemo(() => {
    if (!q.data) return null
    const { axis, split, p } = axes(theme)
    const rows = q.data.rows.filter((r: any) => r.status === 'ok').sort((a: any, b: any) => (b.peak_mw ?? 0) - (a.peak_mw ?? 0))
    return {
      grid: { left: 56, right: 16, top: 36, bottom: 90 },
      legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: number) => `${fmtNum(v, 1)} MW` },
      xAxis: { type: 'category', data: rows.map((r: any) => r.name), ...axis, axisLabel: { ...axis.axisLabel, rotate: 35, interval: 0 } },
      yAxis: { type: 'value', name: 'MW', min: 0, ...axis, ...split },
      series: [
        { name: 'Average (selected dates)', type: 'bar', data: rows.map((r: any) => r.avg_mw), itemStyle: { color: p.series[0], borderRadius: [4, 4, 0, 0] } },
        { name: 'Peak (selected dates)', type: 'bar', data: rows.map((r: any) => r.peak_mw), itemStyle: { color: p.series[2], borderRadius: [4, 4, 0, 0] } },
        { name: `Forecast peak (next ${f.horizon === '24h' ? '24 h' : '7 days'})`, type: 'bar', data: rows.map((r: any) => r.forecast_peak_mw), itemStyle: { color: p.series[1], borderRadius: [4, 4, 0, 0] } },
      ],
    }
  }, [q.data, theme, f.horizon])
  const noData = q.data?.rows.filter((r: any) => r.status !== 'ok') ?? []
  return (
    <Panel title="Location comparison" subtitle="Average and peak for the selected dates, and the forecast peak" provenance={q.data?.provenance}
      actions={<>
        <Segmented label="Level" value={level} onChange={setLevel} options={[{ value: 'district', label: 'Districts' }, { value: 'division', label: 'Divisions' }]} />
        {q.data && <button className="btn btn-sm" onClick={() => toCSV(q.data.rows, `locations_${level}.csv`)}>CSV</button>}
      </>}>
      {q.isLoading && <Skeleton h={340} />}
      {q.isError && <ErrorState error={q.error} />}
      {option && <Chart option={option} height={360} name={`location_comparison_${level}`} ariaLabel="Average, peak and forecast peak by location" />}
      {noData.length > 0 && <p className="mt-1 text-xs text-t2">No data (not shown): {noData.map((r: any) => r.name).join(', ')}</p>}
    </Panel>
  )
}
