import type { ReactNode } from 'react'
import { useFilters, useLocations, useMeta } from '../state'
import { LocationSelect, Segmented } from './ui'

/** One row of filters shared by every chart and the map (changing one updates all of them). */
export function FilterBar({ dates = true, horizon = true, children }: { dates?: boolean; horizon?: boolean; children?: ReactNode }) {
  const f = useFilters()
  const locs = useLocations()
  const meta = useMeta()
  const min = meta.data?.data_start.slice(0, 10)
  const max = meta.data?.latest.slice(0, 10)
  return (
    <div className="mb-4 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-s1 p-2.5">
      <LocationSelect value={f.location} onChange={location => f.set({ location })} locations={locs.data ?? []} className="min-w-[260px] flex-1 sm:flex-none sm:w-[380px]" />
      {dates && (
        <div className="flex items-center gap-1 text-sm">
          <label className="text-t2" htmlFor="f-start">From</label>
          <input id="f-start" type="date" className="input" value={f.start} min={min} max={f.end || max} onChange={e => e.target.value && f.set({ start: e.target.value })} />
          <label className="text-t2" htmlFor="f-end">to</label>
          <input id="f-end" type="date" className="input" value={f.end} min={f.start || min} max={max} onChange={e => e.target.value && f.set({ end: e.target.value })} />
        </div>
      )}
      {horizon && (
        <Segmented label="Forecast horizon" value={f.horizon} onChange={h => f.set({ horizon: h })}
          options={[{ value: '24h', label: 'Next 24 h' }, { value: '7d', label: 'Next 7 days' }]} />
      )}
      {children}
    </div>
  )
}
