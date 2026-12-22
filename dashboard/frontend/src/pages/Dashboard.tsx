import { useQuery } from '@tanstack/react-query'
import { Activity, AlertTriangle, Gauge, Target, Zap } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, qs, type Alert } from '../api'
import { FilterBar } from '../components/FilterBar'
import { ForecastChart } from '../components/ForecastChart'
import { MapView } from '../components/MapView'
import { EmptyState, ErrorState, Kpi, Notice, Panel, QualityBadge, SeverityBadge, Skeleton, StatusBadge } from '../components/ui'
import { fmtIST, fmtMW, fmtNum, fmtPct, fmtShort, KIND_LABEL, LEVEL_LABEL, MODEL_LABEL } from '../lib'
import { endOfDay, useFilters } from '../state'

export default function Dashboard() {
  const f = useFilters()
  const kpi = useQuery({ queryKey: ['kpis', f.location, f.horizon], queryFn: () => api<any>(`/api/kpis${qs({ location: f.location, horizon: f.horizon })}`), refetchInterval: 60_000 })
  const k = kpi.data
  return (
    <div className="mx-auto max-w-[1700px]">
      <FilterBar />
      {kpi.isError && <ErrorState error={kpi.error} retry={() => kpi.refetch()} />}
      {k && <StatusBanner k={k} />}
      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {kpi.isLoading ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} h={112} />) : k && (<>
          <Kpi label="Current load" icon={<Zap size={14} />} value={k.current_mw === null ? 'No data' : fmtNum(k.current_mw, k.current_mw < 100 ? 1 : 0)} unit={k.current_mw === null ? undefined : 'MW'}
            sub={<>at {fmtIST(k.latest)}{k.current_estimated && <span className="ml-1 text-warn">· estimated</span>}</>} />
          <Kpi label="Forecast peak" icon={<Activity size={14} />} value={fmtNum(k.forecast_peak_mw, k.forecast_peak_mw < 100 ? 1 : 0)} unit="MW"
            sub={k.forecast_peak_time ? `${fmtIST(k.forecast_peak_time)} · next ${k.horizon === '24h' ? '24 h' : '7 days'}` : 'no forecast'} />
          <Kpi label="Capacity used" icon={<Gauge size={14} />} value={k.capacity_used_pct === null ? 'Not set' : fmtPct(k.capacity_used_pct, 0)}
            status={k.capacity_status && <StatusBadge status={k.capacity_status} />}
            sub={k.capacity_mw ? `forecast peak of ${fmtMW(k.capacity_mw)} capacity` : 'No capacity in the data: an admin can enter it'} />
          <Kpi label="Active alerts" icon={<AlertTriangle size={14} />} value={k.alerts.active}
            status={k.alerts.critical ? <StatusBadge status="critical" label={`${k.alerts.critical} critical`} /> : k.alerts.warning ? <StatusBadge status="warning" label={`${k.alerts.warning} warning`} /> : <StatusBadge status="normal" label="None" />}
            sub={<Link to={`/alerts?location=${f.location}`} className="text-accent">{k.alerts.new} new · open list</Link>} />
          <Kpi label="Forecast accuracy" icon={<Target size={14} />} value={k.accuracy.mape === null ? '—' : fmtPct(k.accuracy.accuracy_pct, 1)}
            sub={k.accuracy.mape === null ? 'no model for this location' : <>MAPE {fmtPct(k.accuracy.mape)} ({MODEL_LABEL[k.accuracy.model] ?? k.accuracy.model}) vs baseline {fmtPct(k.accuracy.baseline_mape)}
              {!k.accuracy.beats_baseline && <span className="ml-1 font-medium text-warn">· does not beat the baseline</span>}</>} />
        </>)}
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <Panel title="Load by district" subtitle="Hover for details, click to open a location. Play the forecast hour by hour."
          provenance={k?.provenance}>
          <MapView horizon={f.horizon} selected={f.location} onSelect={code => f.set({ location: code })} />
        </Panel>
        <div className="flex min-w-0 flex-col gap-4">
          <TrendPanel />
          <AlertsPanel />
          <DrillDown />
        </div>
      </div>
    </div>
  )
}

function StatusBanner({ k }: { k: any }) {
  const words = k.status === 'critical' ? 'needs attention now' : k.status === 'warning' ? 'has warnings' : k.status === 'no_data' ? 'has no current data' : 'is normal'
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-line bg-s1 px-4 py-3">
      <StatusBadge status={k.status} size="lg" />
      <div className="min-w-0 flex-1 text-base">
        <b>{k.location.name}</b> <span className="text-t2">({LEVEL_LABEL[k.location.level]})</span> {words}.
        <span className="ml-2 text-sm text-t2">
          {k.alerts.critical} critical · {k.alerts.warning} warning alerts · {k.current_mw === null ? 'no reading' : `${fmtMW(k.current_mw)} now`} · peak {fmtMW(k.forecast_peak_mw)} expected {fmtShort(k.forecast_peak_time ?? '')}
        </span>
      </div>
      <QualityBadge status={k.quality?.status} />
    </div>
  )
}

function TrendPanel() {
  const f = useFilters()
  const fc = useQuery({ queryKey: ['forecast', f.location, f.horizon], queryFn: () => api<any>(`/api/forecast${qs({ location: f.location, horizon: f.horizon, history_days: 3 })}`) })
  const hist = useQuery({ enabled: f.ready, queryKey: ['series', f.location, f.start, f.end, '15min'],
    queryFn: () => api<any>(`/api/series${qs({ location: f.location, start: f.start, end: endOfDay(f.end), agg: '15min' })}`) })
  const d = fc.data
  return (
    <Panel title="Actual and forecast" subtitle={`Actual for the selected dates, then the next ${f.horizon === '24h' ? '24 hours' : '7 days'} (MW)`}
      provenance={d?.provenance}
      actions={<a className="btn btn-sm" href={`/api/forecast.csv${qs({ location: f.location, horizon: f.horizon })}`}>CSV</a>}>
      {(fc.isLoading || hist.isLoading) && <Skeleton h={300} />}
      {fc.isError && <ErrorState error={fc.error} retry={() => fc.refetch()} />}
      {d && !d.forecast.length && <EmptyState title="No forecast for this location">Not enough clean data to train a model here.</EmptyState>}
      {d && d.forecast.length > 0 && (<>
        {!d.baseline_beaten && <div className="mb-2"><Notice tone="warning">For this location the chosen model does <b>not</b> beat the seasonal-naive baseline on the test months. Treat the forecast with care.</Notice></div>}
        <ForecastChart name={`forecast_${f.location}`} title="Actual and forecast load" actual={hist.data?.points ?? d.history} forecast={d.forecast} height={300} />
        <p className="mt-1 text-xs text-t2">Model: {MODEL_LABEL[d.model] ?? d.model} · test MAPE {fmtPct(d.best?.mape)} · p10–p90 range held {fmtPct(d.best?.coverage, 0)} of actual values in testing (target 80%).</p>
      </>)}
    </Panel>
  )
}

function AlertsPanel() {
  const f = useFilters()
  const q = useQuery({ queryKey: ['alerts', 'open', f.location], queryFn: () => api<{ alerts: Alert[] }>(`/api/alerts${qs({ status: 'open', location: f.location, limit: 6 })}`), refetchInterval: 30_000 })
  return (
    <Panel title="Active alerts" subtitle="Newest and most severe first" actions={<Link className="btn btn-sm" to={`/alerts?location=${f.location}`}>All alerts</Link>}>
      {q.isLoading && <Skeleton h={160} />}
      {q.isError && <ErrorState error={q.error} />}
      {q.data && !q.data.alerts.length && <EmptyState title="No active alerts here" />}
      <ul className="flex flex-col divide-y divide-line">
        {q.data?.alerts.slice(0, 6).map(a => (
          <li key={a.id} className="flex items-start gap-3 py-2 text-sm">
            <SeverityBadge severity={a.severity} />
            <div className="min-w-0 flex-1">
              <div className="font-medium">{a.location_name} · {KIND_LABEL[a.kind]}</div>
              <div className="line-clamp-2 text-xs text-t2">{a.reason}</div>
            </div>
            <span className="shrink-0 text-xs capitalize text-t2">{a.status}</span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

const CHILD: Record<string, string> = { tpcodl: 'district', district: 'division', division: 'substation' }

function DrillDown() {
  const f = useFilters()
  const loc = useQuery({ queryKey: ['loc', f.location], queryFn: () => api<any>(`/api/locations/${f.location}`) })
  const child = loc.data ? CHILD[loc.data.level] : undefined
  const q = useQuery({ enabled: !!child, queryKey: ['map', child, f.horizon, f.location],
    queryFn: () => api<any>(`/api/map${qs({ level: child, horizon: f.horizon, parent: f.location })}`) })
  if (!child) return null
  const rows = (q.data?.locations ?? []).sort((a: any, b: any) => (b.current_mw ?? -1) - (a.current_mw ?? -1))
  return (
    <Panel title={`Inside ${loc.data.name}`} subtitle={`${rows.length} ${LEVEL_LABEL[child].toLowerCase()}s · click one to drill down`} provenance={q.data?.provenance}>
      {q.isLoading && <Skeleton h={120} />}
      <div className="max-h-72 overflow-y-auto">
        <table className="data">
          <thead><tr><th>{LEVEL_LABEL[child]}</th><th>Status</th><th className="num">Current</th><th className="num">Forecast peak</th><th>Quality</th></tr></thead>
          <tbody>
            {rows.map((r: any) => (
              <tr key={r.code} className="cursor-pointer hover:bg-s2" onClick={() => r.status !== 'no_data' && f.set({ location: r.code })}>
                <td>{r.name}</td><td><StatusBadge status={r.status} /></td>
                <td className="num">{r.status === 'no_data' ? 'No data' : fmtMW(r.current_mw)}</td>
                <td className="num">{fmtMW(r.forecast_peak_mw)}</td><td><QualityBadge status={r.quality} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}
