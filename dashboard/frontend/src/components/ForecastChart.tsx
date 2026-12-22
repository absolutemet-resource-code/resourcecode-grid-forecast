import { useMemo } from 'react'
import { fmtNum, fmtShort, useTheme } from '../lib'
import { axes, Chart } from './Chart'

export interface Pt { t: string; mw?: number | null; y?: number | null; est?: boolean }
export interface FPt { t: string; yhat?: number | null; best?: number | null; p10: number | null; p90: number | null }

/**
 * Actual (solid) vs forecast (orange) with a shaded p10-p90 range. Estimated actual blocks are drawn
 * dashed; missing blocks are gaps. One y-axis (MW).
 */
export function ForecastChart({ actual, forecast, height = 320, name, title, zoom = true, extra = [] }: {
  actual: Pt[]; forecast: FPt[]; height?: number; name: string; title: string; zoom?: boolean
  extra?: { name: string; slot?: number; data: { t: string; v: number | null }[] }[]
}) {
  const theme = useTheme()
  const option = useMemo(() => {
    const { axis, split, p } = axes(theme)
    const times = Array.from(new Set([...actual.map(a => a.t), ...forecast.map(f => f.t)])).sort()
    const A = new Map(actual.map(a => [a.t, a]))
    const F = new Map(forecast.map(f => [f.t, f]))
    const val = (a?: Pt) => (a ? (a.mw ?? a.y ?? null) : null)
    const measured = times.map(t => { const a = A.get(t); return a && !a.est ? val(a) : null })
    // estimated segment: include neighbours so the dashed line joins the solid one
    const estimated = times.map((t, i) => {
      const a = A.get(t)
      const near = [times[i - 1], t, times[i + 1]].some(x => x && A.get(x)?.est)
      return a && near ? val(a) : null
    })
    const fc = times.map(t => { const f = F.get(t); return f ? (f.yhat ?? f.best ?? null) : null })
    const lo = times.map(t => F.get(t)?.p10 ?? null)
    const band = times.map(t => { const f = F.get(t); return f && f.p10 !== null && f.p90 !== null ? f.p90 - f.p10 : null })
    const series: any[] = [
      { name: 'Range low', type: 'line', data: lo, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 }, tooltip: { show: false }, silent: true },
      { name: 'Forecast range (p10–p90)', type: 'line', data: band, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 },
        areaStyle: { color: p.series[1], opacity: theme === 'dark' ? 0.22 : 0.18 }, silent: true },
      { name: 'Actual', type: 'line', data: measured, symbol: 'none', lineStyle: { width: 2, color: p.series[0] }, itemStyle: { color: p.series[0] }, connectNulls: false },
      { name: 'Actual (estimated)', type: 'line', data: estimated, symbol: 'none', lineStyle: { width: 2, type: 'dashed', color: p.series[0] }, itemStyle: { color: p.series[0] } },
      { name: 'Forecast', type: 'line', data: fc, symbol: 'none', lineStyle: { width: 2, color: p.series[1] }, itemStyle: { color: p.series[1] } },
      ...extra.map((e, i) => {
        const m = new Map(e.data.map(d => [d.t, d.v]))
        return { name: e.name, type: 'line', data: times.map(t => m.get(t) ?? null), symbol: 'none', lineStyle: { width: 1.5, color: p.series[(e.slot ?? 2 + i) % p.series.length] }, itemStyle: { color: p.series[(e.slot ?? 2 + i) % p.series.length] } }
      }),
    ]
    return {
      grid: { left: 56, right: 16, top: 52, bottom: zoom ? 64 : 28 },
      legend: { top: 0, left: 0, textStyle: { color: p.text2, fontSize: 11 }, data: ['Actual', 'Actual (estimated)', 'Forecast', 'Forecast range (p10–p90)', ...extra.map(e => e.name)] },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'line' },
        formatter: (ps: any[]) => {
          const i = ps[0]?.dataIndex
          const t = times[i]
          const rows = [`<b>${fmtShort(t)} IST</b>`]
          const a = A.get(t), f = F.get(t)
          if (a) rows.push(`Actual: <b>${val(a) === null ? 'missing' : fmtNum(val(a), 1) + ' MW'}</b>${a.est ? ' (estimated)' : ''}`)
          if (f) rows.push(`Forecast: <b>${fmtNum(f.yhat ?? f.best, 1)} MW</b>`, `Range: ${fmtNum(f.p10, 1)} – ${fmtNum(f.p90, 1)} MW`)
          for (const s of ps) if (extra.some(e => e.name === s.seriesName) && s.value !== null) rows.push(`${s.seriesName}: ${fmtNum(s.value, 1)} MW`)
          return rows.join('<br/>')
        },
      },
      xAxis: { type: 'category', data: times, boundaryGap: false, ...axis, axisLabel: { ...axis.axisLabel, formatter: (v: string) => fmtShort(v) } },
      yAxis: { type: 'value', name: 'MW', nameGap: 10, min: 0, ...axis, ...split },
      dataZoom: zoom ? [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 8, borderColor: p.grid, textStyle: { color: p.text2 } }] : [],
      series,
    }
  }, [actual, forecast, theme, zoom, extra])
  return <Chart option={option} height={height} name={name} ariaLabel={title} />
}
