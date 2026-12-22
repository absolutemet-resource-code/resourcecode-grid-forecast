import { useQuery } from '@tanstack/react-query'
import 'echarts-gl'
import { RotateCcw } from 'lucide-react'
import { useMemo, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, qs } from '../api'
import { axes, Chart } from '../components/Chart'
import { FilterBar } from '../components/FilterBar'
import { Heatmap } from '../components/Heatmap'
import { EmptyState, ErrorState, Notice, Panel, Segmented, Skeleton } from '../components/ui'
import { fmtMW, fmtNum, fmtShort, hasWebGL, MODEL_LABEL, MODELS, palette, STATUS, useMedia, useTheme } from '../lib'
import { endOfDay, useFilters } from '../state'

const GL = hasWebGL()

/** 2D/3D switch: tall 3D bars can hide values behind them, so 2D is always one click away. */
function useDim() {
  const mobile = useMedia('(max-width: 768px)')
  const [dim, setDim] = useState<'2d' | '3d'>(mobile || !GL ? '2d' : '3d')
  return [dim, setDim] as const
}

function DimSwitch({ dim, setDim, onReset }: { dim: string; setDim: (d: '2d' | '3d') => void; onReset?: () => void }) {
  return (<>
    <Segmented label="2D or 3D" value={dim as '2d' | '3d'} onChange={d => setDim(d)} options={[{ value: '2d', label: '2D' }, ...(GL ? [{ value: '3d' as const, label: '3D' }] : [])]} />
    {dim === '3d' && onReset && <button className="btn btn-sm" onClick={onReset} aria-label="Reset 3D view"><RotateCcw size={14} /> Reset view</button>}
  </>)
}

function gl3d(theme: 'dark' | 'light', xName: string, yName: string, zName: string, viewKey: number) {
  const p = palette(theme)
  const ax = { nameTextStyle: { color: p.text2, fontSize: 11 }, axisLabel: { color: p.text2, fontSize: 10 }, axisLine: { lineStyle: { color: p.axis } },
    splitLine: { lineStyle: { color: p.grid } }, axisPointer: { lineStyle: { color: p.text } } }
  return {
    xAxis3D: { name: xName, ...ax }, yAxis3D: { name: yName, ...ax }, zAxis3D: { name: zName, min: 0, ...ax },
    grid3D: {
      boxWidth: 120, boxDepth: 90, boxHeight: 60, environment: 'none',
      // viewKey changes on "Reset view" so the camera goes back to the start angle
      viewControl: { alpha: 28 + viewKey * 0, beta: 40, distance: 230, rotateSensitivity: 1, zoomSensitivity: 1, panSensitivity: 1 },
      light: { main: { intensity: 1.1, shadow: false }, ambient: { intensity: 0.45 } },
      axisPointer: { show: true },
    },
  }
}

export default function ThreeD() {
  return (
    <div className="mx-auto flex max-w-[1700px] flex-col gap-4">
      <FilterBar />
      {!GL && <Notice tone="warning">WebGL is not available in this browser, so the views open in 2D.</Notice>}
      <div className="grid grid-cols-1 gap-4 2xl:grid-cols-2">
        <SurfaceView />
        <MapColumns />
        <LocationsByHour />
        <ModelErrors />
      </div>
    </div>
  )
}

function View({ title, subtitle, provenance, actions, children }: { title: string; subtitle: string; provenance?: any; actions: ReactNode; children: ReactNode }) {
  return <Panel title={title} subtitle={subtitle} provenance={provenance} actions={actions}>{children}</Panel>
}

// ---------------------------------------------------------------- 1. load surface
function SurfaceView() {
  const f = useFilters()
  const theme = useTheme()
  const [dim, setDim] = useDim()
  const [mode, setMode] = useState<'date' | 'weekday'>('date')
  const [kind, setKind] = useState<'surface' | 'bar'>('bar')
  const [view, setView] = useState(0)
  const q = useQuery({ enabled: f.ready, queryKey: ['surface', f.location, f.start, f.end, mode],
    queryFn: () => api<any>(`/api/3d/surface${qs({ location: f.location, start: f.start, end: endOfDay(f.end), mode })}`) })
  const option = useMemo(() => {
    if (!q.data || dim === '2d') return null
    const p = palette(theme)
    const d = q.data
    const data: [number, number, number | null][] = []
    d.values.forEach((row: (number | null)[], h: number) => row.forEach((v, c) => data.push([h, c, v])))
    const vals = data.map(x => x[2]).filter((v): v is number => v !== null)
    const cols = d.columns.map((c: string) => (c.length === 10 ? c.slice(5) : c))
    return {
      tooltip: { formatter: (pt: any) => `${d.columns[pt.value[1]]}, ${String(pt.value[0]).padStart(2, '0')}:00 IST<br/><b>${pt.value[2] === null ? 'No data' : fmtMW(pt.value[2], 1)}</b>` },
      visualMap: { show: true, min: 0, max: Math.max(...vals, 1), dimension: 2, inRange: { color: p.seq }, textStyle: { color: p.text2 }, right: 0, bottom: 10, calculable: true, text: ['MW', ''] },
      ...gl3d(theme, 'Hour (IST)', mode === 'date' ? 'Date' : 'Weekday', 'MW', view),
      xAxis3D: { ...gl3d(theme, '', '', '', 0).xAxis3D, name: 'Hour (IST)', type: 'value', min: 0, max: 23 },
      yAxis3D: { ...gl3d(theme, '', '', '', 0).yAxis3D, name: mode === 'date' ? 'Date' : 'Weekday', type: 'category', data: cols },
      series: [kind === 'surface'
        ? { type: 'surface', data: data.map(x => [x[0], x[1], x[2] ?? '-']), shading: 'lambert', wireframe: { show: true, lineStyle: { color: p.grid } } }
        : { type: 'bar3D', data: data.filter(x => x[2] !== null).map(x => ({ value: [x[0], x[1], x[2]] })), shading: 'lambert', barSize: Math.max(0.6, 6 / Math.sqrt(cols.length)) }],
    }
  }, [q.data, theme, dim, kind, view, mode])
  return (
    <View title="Load by hour and day (3D heat map)" subtitle="X = hour, Y = date or weekday, height and colour = MW. Drag to rotate, scroll to zoom, right-drag to pan."
      provenance={q.data?.provenance}
      actions={<>
        <DimSwitch dim={dim} setDim={setDim} onReset={() => setView(v => v + 1)} />
        <Segmented label="Y axis" value={mode} onChange={setMode} options={[{ value: 'date', label: 'Date' }, { value: 'weekday', label: 'Weekday' }]} />
        {dim === '3d' && <Segmented label="3D form" value={kind} onChange={setKind} options={[{ value: 'bar', label: 'Bars' }, { value: 'surface', label: 'Surface' }]} />}
      </>}>
      {q.isLoading && <Skeleton h={420} />}
      {q.isError && <ErrorState error={q.error} />}
      {q.data && dim === '2d' && <Heatmap m={q.data} name="load_heatmap_2d" title="Load by hour and day" height={420} />}
      {option && <Chart key={`s${view}`} option={option} height={420} name="load_surface_3d" ariaLabel="3D load by hour and day" />}
    </View>
  )
}

// ---------------------------------------------------------------- 2. 3D Odisha map with columns
function MapColumns() {
  const f = useFilters()
  const theme = useTheme()
  const nav = useNavigate()
  const [dim, setDim] = useDim()
  const [frame, setFrame] = useState(-1)
  const [view, setView] = useState(0)
  const [picked, setPicked] = useState<any>(null)
  const geo = useQuery({ queryKey: ['geo'], queryFn: () => api<any>('/api/geo/districts'), staleTime: Infinity })
  const q = useQuery({ queryKey: ['map', 'district', f.horizon], queryFn: () => api<any>(`/api/map${qs({ level: 'district', horizon: f.horizon })}`) })
  const rows = useMemo(() => (q.data?.locations ?? []).map((l: any) => ({ ...l, v: l.status === 'no_data' ? null : frame < 0 ? l.current_mw : l.frames?.[frame] ?? null })), [q.data, frame])
  const vmax = Math.max(1, ...(q.data?.locations ?? []).flatMap((l: any) => [l.current_mw ?? 0, ...((l.frames ?? []).map((x: any) => x ?? 0))]))
  const colour = (l: any) => {
    const p = palette(theme)
    if (l.v === null) return p.nodata
    if (l.capacity_mw) {
      const pct = 100 * l.v / l.capacity_mw
      return pct > q.data.thresholds.critical ? STATUS.critical.color : pct > q.data.thresholds.warning ? STATUS.warning.color : STATUS.normal.color
    }
    return p.seq[Math.min(p.seq.length - 1, Math.round(Math.sqrt(l.v / vmax) * (p.seq.length - 1)))]
  }
  const option = useMemo(() => {
    if (!q.data || !geo.data) return null
    const p = palette(theme)
    if (dim === '2d') {
      const { axis, split } = axes(theme)
      const s = [...rows].sort((a, b) => (b.v ?? -1) - (a.v ?? -1))
      return {
        grid: { left: 110, right: 30, top: 10, bottom: 30 },
        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: number) => (v === null ? 'No data' : fmtMW(v, 1)) },
        xAxis: { type: 'value', name: 'MW', min: 0, max: Math.ceil(vmax), ...axis, ...split },
        yAxis: { type: 'category', data: s.map(r => r.name), inverse: true, ...axis },
        series: [{ type: 'bar', data: s.map(r => ({ value: r.v, itemStyle: { color: colour(r), borderRadius: [0, 4, 4, 0] } })),
          label: { show: true, position: 'right', color: p.text2, fontSize: 11, formatter: (x: any) => (x.value === null ? 'No data' : fmtNum(x.value, 0)) } }],
      }
    }
    // district outlines on the floor (z = 0), columns on a real MW axis
    const outline = theme === 'dark' ? '#6b7280' : '#9aa1ab'
    const rings: number[][][] = []
    for (const ft of geo.data.features) {
      const polys = ft.geometry.type === 'MultiPolygon' ? ft.geometry.coordinates : [ft.geometry.coordinates]
      for (const poly of polys) rings.push(poly[0])
    }
    const g = gl3d(theme, 'Longitude', 'Latitude', 'MW', view)
    return {
      tooltip: { formatter: (pt: any) => { const l = rows.find((r: any) => r.name === pt.name); return l ? `<b>${l.name}</b><br/>${l.v === null ? 'No data' : fmtMW(l.v, 1)}<br/>${l.capacity_mw ? `Capacity used ${fmtNum(100 * l.v / l.capacity_mw, 0)}%` : 'Capacity not set'}` : '' } },
      ...g,
      grid3D: { ...g.grid3D, boxWidth: 100, boxDepth: 100 * 5.3 / 6.5, boxHeight: 55, viewControl: { alpha: 35, beta: 10, distance: 200 } },
      xAxis3D: { ...g.xAxis3D, type: 'value', min: 81.3, max: 87.6, axisLabel: { ...g.xAxis3D.axisLabel, formatter: (v: number) => `${v.toFixed(1)}°E` } },
      yAxis3D: { ...g.yAxis3D, type: 'value', min: 17.7, max: 22.7, axisLabel: { ...g.yAxis3D.axisLabel, formatter: (v: number) => `${v.toFixed(1)}°N` } },
      zAxis3D: { ...g.zAxis3D, min: 0, max: Math.ceil(vmax / 100) * 100 },
      series: [
        ...rings.map(r => ({ type: 'line3D', data: r.map(c => [c[0], c[1], 0]), lineStyle: { color: outline, width: 1 }, silent: true })),
        { type: 'bar3D', shading: 'lambert', barSize: 2.4, minHeight: 0,
          data: rows.filter((l: any) => l.lat !== null).map((l: any) => ({ name: l.name, value: [l.lon, l.lat, l.v ?? 0], itemStyle: { color: colour(l) } })) },
      ],
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.data, geo.data, rows, dim, theme, vmax, view])
  const times: string[] = q.data?.times ?? []
  return (
    <View title="3D Odisha map: load by district" subtitle="One column per district at its centre; height = MW (same scale for all), colour = capacity used % or MW when capacity is not set. Click a column."
      provenance={q.data?.provenance} actions={<DimSwitch dim={dim} setDim={setDim} onReset={() => setView(v => v + 1)} />}>
      {(q.isLoading || geo.isLoading) && <Skeleton h={420} />}
      {q.isError && <ErrorState error={q.error} />}
      {option && <Chart key={`m${dim}${view}`} option={option} height={420} name="district_columns" ariaLabel="Load by district as 3D columns"
        onClick={pt => { const l = rows.find((r: any) => r.name === pt.name); if (l) { setPicked(l); f.set({ location: l.code }) } }} />}
      <div className="mt-2 flex items-center gap-2">
        <input type="range" min={-1} max={Math.max(times.length - 1, 0)} value={frame} onChange={e => setFrame(Number(e.target.value))} className="flex-1" aria-label="Forecast hour" />
        <span className="tabular w-44 text-right text-xs">{frame < 0 ? 'Current (latest data)' : `Forecast ${fmtShort(times[frame])} IST`}</span>
      </div>
      {picked && (
        <div className="mt-2 flex flex-wrap items-center gap-3 rounded-lg border border-line bg-s2 px-3 py-2 text-sm">
          <b>{picked.name}</b><span>{picked.v === null ? 'No data' : fmtMW(picked.v, 1)}</span><span className="text-t2">Forecast peak {fmtMW(picked.forecast_peak_mw)}</span>
          <button className="btn btn-sm ml-auto" onClick={() => nav('/')}>Open on dashboard</button>
        </div>
      )}
      <p className="mt-1 text-xs text-t2">Districts are placed at their centre; substations have no coordinates in the data.</p>
    </View>
  )
}

// ---------------------------------------------------------------- 3. locations x hour
function LocationsByHour() {
  const f = useFilters()
  const theme = useTheme()
  const [dim, setDim] = useDim()
  const [level, setLevel] = useState('district')
  const [source, setSource] = useState<'actual' | 'forecast'>('actual')
  const [view, setView] = useState(0)
  const q = useQuery({ enabled: f.ready, queryKey: ['3dloc', level, source, f.end, f.horizon],
    queryFn: () => api<any>(`/api/3d/locations${qs({ level, source, day: f.end, horizon: f.horizon })}`) })
  const option = useMemo(() => {
    if (!q.data || dim === '2d') return null
    const p = palette(theme)
    const d = q.data
    const data: any[] = []
    d.values.forEach((row: (number | null)[], li: number) => row.forEach((v, h) => v !== null && data.push({ value: [h, li, v] })))
    const vmax = Math.max(1, ...data.map(x => x.value[2]))
    const g = gl3d(theme, 'Hour (IST)', 'Location', 'MW', view)
    return {
      tooltip: { formatter: (pt: any) => `<b>${d.locations[pt.value[1]]}</b>, ${String(pt.value[0]).padStart(2, '0')}:00 IST<br/>${fmtMW(pt.value[2], 1)}` },
      visualMap: { show: true, min: 0, max: vmax, dimension: 2, inRange: { color: p.seq }, textStyle: { color: p.text2 }, right: 0, bottom: 10, text: ['MW', ''] },
      ...g,
      xAxis3D: { ...g.xAxis3D, type: 'value', min: 0, max: 23 },
      yAxis3D: { ...g.yAxis3D, type: 'category', data: d.locations },
      series: [{ type: 'bar3D', data, shading: 'lambert', barSize: 3 }],
    }
  }, [q.data, theme, dim, view])
  const m2d = q.data && { hours: q.data.hours, columns: q.data.locations, values: q.data.hours.map((h: number) => q.data.values.map((r: any[]) => r[h] ?? null)) }
  return (
    <View title="Location comparison by hour" subtitle={`X = hour, Y = location, height = MW. ${source === 'actual' ? `Actual on ${q.data?.day?.slice(0, 10) ?? f.end}` : 'First forecast day'}; one shared scale.`}
      provenance={q.data?.provenance}
      actions={<>
        <DimSwitch dim={dim} setDim={setDim} onReset={() => setView(v => v + 1)} />
        <Segmented label="Level" value={level} onChange={setLevel} options={[{ value: 'district', label: 'Districts' }, { value: 'division', label: 'Divisions' }]} />
        <Segmented label="Source" value={source} onChange={setSource} options={[{ value: 'actual', label: 'Actual' }, { value: 'forecast', label: 'Forecast' }]} />
      </>}>
      {q.isLoading && <Skeleton h={420} />}
      {q.isError && <ErrorState error={q.error} />}
      {q.data && !q.data.locations.length && <EmptyState title="No locations with data" />}
      {m2d && dim === '2d' && <Heatmap m={m2d} name="locations_by_hour_2d" title="Load by location and hour" height={420} />}
      {option && <Chart key={`l${view}`} option={option} height={420} name="locations_by_hour_3d" ariaLabel="3D load by location and hour" />}
    </View>
  )
}

// ---------------------------------------------------------------- 4. model errors
function ModelErrors() {
  const f = useFilters()
  const theme = useTheme()
  const [dim, setDim] = useDim()
  const [metric, setMetric] = useState<'mape' | 'mae' | 'rmse'>('mape')
  const [view, setView] = useState(0)
  const ref = useRef(0)
  const q = useQuery({ queryKey: ['models', f.horizon, 'district'], queryFn: () => api<any>(`/api/models${qs({ horizon: f.horizon, level: 'district' })}`) })
  const shaped = useMemo(() => {
    if (!q.data) return null
    const models = MODELS.filter(m => m !== 'share').filter(m => q.data.rows.some((r: any) => r.model === m))
    const locs: string[] = Array.from(new Set<string>(q.data.rows.map((r: any) => r.name)))
    const get = (m: string, l: string) => q.data.rows.find((r: any) => r.model === m && r.name === l)?.[metric] ?? null
    return { models, locs, get }
  }, [q.data, metric])
  const unit = metric === 'mape' ? '%' : 'MW'
  const option = useMemo(() => {
    if (!shaped) return null
    const p = palette(theme)
    const { models, locs, get } = shaped
    if (dim === '2d') {
      const { axis, split } = axes(theme)
      return {
        grid: { left: 56, right: 16, top: 36, bottom: 70 }, legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: number) => `${fmtNum(v, 1)} ${unit}` },
        xAxis: { type: 'category', data: locs, ...axis, axisLabel: { ...axis.axisLabel, rotate: 30, interval: 0 } },
        yAxis: { type: 'value', name: `${metric.toUpperCase()} (${unit})`, min: 0, ...axis, ...split },
        series: models.map((m, i) => ({ name: MODEL_LABEL[m], type: 'bar', data: locs.map(l => get(m, l)), itemStyle: { color: p.series[i], borderRadius: [4, 4, 0, 0] } })),
      }
    }
    const data: any[] = []
    models.forEach((m, mi) => locs.forEach((l, li) => { const v = get(m, l); if (v !== null) data.push({ value: [mi, li, v], itemStyle: { color: p.series[mi] } }) }))
    const g = gl3d(theme, 'Model', 'Location', `${metric.toUpperCase()} (${unit})`, view)
    return {
      tooltip: { formatter: (pt: any) => `<b>${locs[pt.value[1]]}</b><br/>${MODEL_LABEL[models[pt.value[0]]]}: ${fmtNum(pt.value[2], 2)} ${unit}` },
      ...g,
      xAxis3D: { ...g.xAxis3D, type: 'category', data: models.map(m => MODEL_LABEL[m]) },
      yAxis3D: { ...g.yAxis3D, type: 'category', data: locs },
      series: [{ type: 'bar3D', data, shading: 'lambert', barSize: 6 }],
    }
  }, [shaped, theme, dim, metric, view, unit])
  ref.current = view
  return (
    <View title="Model comparison (error)" subtitle="X = model, Y = district, height = test-month error. Lower is better; colour = model."
      provenance={q.data?.provenance}
      actions={<>
        <DimSwitch dim={dim} setDim={setDim} onReset={() => setView(v => v + 1)} />
        <Segmented label="Error metric" value={metric} onChange={setMetric} options={[{ value: 'mape', label: 'MAPE' }, { value: 'mae', label: 'MAE' }, { value: 'rmse', label: 'RMSE' }]} />
      </>}>
      {q.isLoading && <Skeleton h={420} />}
      {q.isError && <ErrorState error={q.error} />}
      {option && <Chart key={`e${dim}${view}`} option={option} height={420} name={`model_errors_${metric}`} ariaLabel="Model error by district" />}
      {shaped && dim === '3d' && (
        <div className="mt-2 flex flex-wrap gap-3 text-xs">{shaped.models.map((m, i) => (
          <span key={m} className="flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: palette(theme).series[i] }} />{MODEL_LABEL[m]}</span>))}
        </div>
      )}
    </View>
  )
}
