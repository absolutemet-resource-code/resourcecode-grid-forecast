import { useQuery } from '@tanstack/react-query'
import L from 'leaflet'
import { Pause, Play } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, qs } from '../api'
import { fmtMW, fmtPct, fmtShort, palette, STATUS, useTheme } from '../lib'
import { ErrorState, Segmented, Skeleton } from './ui'

interface MapLoc {
  code: string; name: string; level: string; district: string | null; lat: number | null; lon: number | null
  capacity_mw: number | null; quality: string; status: string; current_mw: number | null; forecast_peak_mw: number | null
  forecast_peak_time?: string; frames: (number | null)[] | null; capacity_used_pct?: number
}
interface MapData { times: string[]; locations: MapLoc[]; thresholds: { warning: number; critical: number } }

const ODISHA_BOUNDS: L.LatLngBoundsExpression = [[17.7, 81.3], [22.6, 87.6]]

/**
 * Districts coloured by capacity used % (status colours at the admin thresholds) when every shown
 * location has a capacity; otherwise by load in MW (one blue sequential ramp). Districts without
 * data are grey "No data", never zero. A slider plays the forecast hour by hour.
 */
export function MapView({ horizon, selected, onSelect, height = 460 }: {
  horizon: string; selected?: string; onSelect: (code: string, level: string) => void; height?: number
}) {
  const theme = useTheme()
  const p = palette(theme)
  const [level, setLevel] = useState<'district' | 'division' | 'substation'>('district')
  const [frame, setFrame] = useState(-1)          // -1 = current (latest actual)
  const [playing, setPlaying] = useState(false)
  const [basemap, setBasemap] = useState(false)   // off by default: works offline, districts need no tiles
  const geo = useQuery({ queryKey: ['geo'], queryFn: () => api<any>('/api/geo/districts'), staleTime: Infinity })
  const data = useQuery({ queryKey: ['map', 'district', horizon], queryFn: () => api<MapData>(`/api/map${qs({ level: 'district', horizon })}`) })
  const points = useQuery({ queryKey: ['map', level, horizon], enabled: level !== 'district',
    queryFn: () => api<MapData>(`/api/map${qs({ level, horizon })}`) })
  const el = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const layer = useRef<L.GeoJSON | null>(null)
  const markers = useRef<L.LayerGroup | null>(null)
  const tiles = useRef<L.TileLayer | null>(null)
  const times = data.data?.times ?? []

  useEffect(() => {
    if (!playing) return
    const id = setInterval(() => setFrame(f => (f + 1 >= times.length ? 0 : f + 1)), 700)
    return () => clearInterval(id)
  }, [playing, times.length])

  const byDistrict = useMemo(() => Object.fromEntries((data.data?.locations ?? []).map(l => [l.district, l])), [data.data])
  const value = (l: MapLoc | undefined) => !l || l.status === 'no_data' ? null : frame < 0 ? l.current_mw : l.frames?.[frame] ?? null
  const useCapacity = (data.data?.locations ?? []).filter(l => l.status !== 'no_data').every(l => l.capacity_mw)
  const vals = (data.data?.locations ?? []).flatMap(l => [l.current_mw, ...(l.frames ?? [])]).filter((v): v is number => v !== null)
  const vmax = vals.length ? Math.max(...vals) : 1
  const colourFor = (l: MapLoc | undefined) => {
    const v = value(l)
    if (!l || v === null) return p.nodata
    if (useCapacity && l.capacity_mw) {
      const pct = (100 * v) / l.capacity_mw
      return pct > data.data!.thresholds.critical ? STATUS.critical.color : pct > data.data!.thresholds.warning ? STATUS.warning.color : STATUS.normal.color
    }
    const t = Math.sqrt(Math.min(v / vmax, 1))            // sqrt so small districts stay visible next to Khordha
    return p.seq[Math.min(p.seq.length - 1, Math.floor(t * (p.seq.length - 1) + 0.5))]
  }

  // create map once
  useEffect(() => {
    if (!el.current || map.current) return
    const m = L.map(el.current, { zoomControl: true, attributionControl: true, minZoom: 6, maxZoom: 12 })
    m.fitBounds(ODISHA_BOUNDS)
    map.current = m
    markers.current = L.layerGroup().addTo(m)
    return () => { m.remove(); map.current = null }
  }, [])

  useEffect(() => {
    const m = map.current
    if (!m) return
    tiles.current?.remove()
    if (basemap) {
      tiles.current = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors · Boundaries: geoBoundaries (ODbL)', maxZoom: 12, opacity: theme === 'dark' ? 0.35 : 0.8,
      }).addTo(m)
    }
  }, [basemap, theme])

  // districts layer
  useEffect(() => {
    const m = map.current
    if (!m || !geo.data) return
    layer.current?.remove()
    layer.current = L.geoJSON(geo.data, {
      style: f => {
        const l = byDistrict[f?.properties.district]
        const sel = l && l.code === selected
        return { color: sel ? p.text : theme === 'dark' ? '#0f1114' : '#ffffff', weight: sel ? 3 : 1, fillColor: colourFor(l), fillOpacity: l ? 0.85 : 0.35 }
      },
      onEachFeature: (f, lyr) => {
        const l = byDistrict[f.properties.district]
        const v = value(l)
        const status = l ? (STATUS as any)[l.status]?.label ?? l.status : 'No data (not in TPCODL feeder data)'
        lyr.bindTooltip(
          `<b>${f.properties.district}</b><br/>` + (l ? (
            `${frame < 0 ? 'Current load' : 'Forecast ' + fmtShort(times[frame])}: <b>${v === null ? 'No data' : fmtMW(v)}</b><br/>` +
            `Forecast peak: ${fmtMW(l.forecast_peak_mw)}${l.forecast_peak_time ? ' at ' + fmtShort(l.forecast_peak_time) : ''}<br/>` +
            (l.capacity_mw ? `Capacity used: ${fmtPct(l.capacity_used_pct)} of ${fmtMW(l.capacity_mw)}<br/>` : 'Capacity: not set<br/>') +
            `Status: <b>${status}</b>`) : status), { sticky: true })
        if (l) lyr.on('click', () => onSelect(l.code, 'district'))
      },
    }).addTo(m)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [geo.data, data.data, frame, selected, theme])

  // division / substation markers (only those with coordinates)
  useEffect(() => {
    const g = markers.current
    if (!g) return
    g.clearLayers()
    if (level === 'district' || !points.data) return
    for (const l of points.data.locations) {
      if (l.lat === null || l.lon === null) continue
      const v = l.status === 'no_data' ? null : frame < 0 ? l.current_mw : l.frames?.[frame] ?? null
      L.circleMarker([l.lat, l.lon], { radius: 7, color: p.surface, weight: 2, fillColor: v === null ? p.nodata : (STATUS as any)[l.status]?.color ?? p.series[0], fillOpacity: 0.95 })
        .bindTooltip(`<b>${l.name}</b><br/>Load: ${v === null ? 'No data' : fmtMW(v)}<br/>Forecast peak: ${fmtMW(l.forecast_peak_mw)}`)
        .on('click', () => onSelect(l.code, l.level)).addTo(g)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [points.data, level, frame, theme])

  const withCoords = (points.data?.locations ?? []).filter(l => l.lat !== null).length
  if (data.isError) return <ErrorState error={data.error} retry={() => data.refetch()} />
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Map level" value={level} onChange={v => setLevel(v)}
          options={[{ value: 'district', label: 'Districts' }, { value: 'division', label: '+ Divisions' }, { value: 'substation', label: '+ Substations' }]} />
        <label className="flex items-center gap-1.5 text-xs text-t2"><input type="checkbox" checked={basemap} onChange={e => setBasemap(e.target.checked)} /> Base map</label>
        {level !== 'district' && points.data && (
          <span className="text-xs text-t2">{withCoords} of {points.data.locations.length} have coordinates (an admin can add them); click a district to drill down.</span>
        )}
      </div>
      <div className="relative">
        {(data.isLoading || geo.isLoading) && <div className="absolute inset-0 z-[500]"><Skeleton h={height} /></div>}
        <div ref={el} style={{ height }} className="w-full overflow-hidden rounded-lg border border-line" role="application" aria-label="Map of Odisha districts coloured by load" />
        <Legend useCapacity={useCapacity} vmax={vmax} thresholds={data.data?.thresholds} />
      </div>
      <div className="flex items-center gap-2">
        <button className="btn btn-sm" onClick={() => { if (frame < 0) setFrame(0); setPlaying(x => !x) }} disabled={!times.length}
          aria-label={playing ? 'Pause forecast animation' : 'Play forecast hour by hour'}>
          {playing ? <Pause size={14} /> : <Play size={14} />}
        </button>
        <input type="range" min={-1} max={Math.max(times.length - 1, 0)} value={frame} className="flex-1"
          onChange={e => { setPlaying(false); setFrame(Number(e.target.value)) }} aria-label="Forecast hour" />
        <span className="tabular w-44 text-right text-xs">{frame < 0 ? 'Current (latest data)' : `Forecast ${fmtShort(times[frame])} IST`}</span>
      </div>
    </div>
  )
}

function Legend({ useCapacity, vmax, thresholds }: { useCapacity: boolean; vmax: number; thresholds?: { warning: number; critical: number } }) {
  const theme = useTheme()
  const p = palette(theme)
  return (
    <div className="absolute bottom-2 left-2 z-[400] rounded-lg border border-line bg-s1/95 px-3 py-2 text-[11px] shadow">
      {useCapacity && thresholds ? (
        <div className="flex flex-col gap-0.5">
          <b className="text-t1">Capacity used</b>
          <span><i style={{ background: STATUS.normal.color }} className="mr-1 inline-block h-2.5 w-2.5 rounded-sm" />✓ Normal ≤ {thresholds.warning}%</span>
          <span><i style={{ background: STATUS.warning.color }} className="mr-1 inline-block h-2.5 w-2.5 rounded-sm" />! Warning &gt; {thresholds.warning}%</span>
          <span><i style={{ background: STATUS.critical.color }} className="mr-1 inline-block h-2.5 w-2.5 rounded-sm" />▲ Critical &gt; {thresholds.critical}%</span>
        </div>
      ) : (
        <div className="flex flex-col gap-1">
          <b className="text-t1">Load (MW, square-root scale)</b>
          <div className="flex items-center gap-1">
            <span>0</span>
            <span className="h-2.5 w-28 rounded-sm" style={{ background: `linear-gradient(90deg, ${p.seq.join(',')})` }} />
            <span className="tabular">{Math.round(vmax)}</span>
          </div>
          <span className="text-t2">Capacity not set: colour shows MW</span>
        </div>
      )}
      <span className="mt-1 flex items-center gap-1"><i style={{ background: p.nodata }} className="inline-block h-2.5 w-2.5 rounded-sm" />No data</span>
    </div>
  )
}
