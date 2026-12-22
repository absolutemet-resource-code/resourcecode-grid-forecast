import { useMemo } from 'react'
import { fmtNum, palette, useTheme } from '../lib'
import { axes, Chart } from './Chart'

export interface Matrix { hours: number[]; columns: string[]; values: (number | null)[][] }

/** Hour (rows) x weekday/date (columns). Sequential blue, or diverging blue/red centred on 0. */
export function Heatmap({ m, title, name, height = 340, min, max, diverging = false, unit = 'MW', highlight = false }: {
  m: Matrix; title: string; name: string; height?: number; min?: number; max?: number; diverging?: boolean; unit?: string; highlight?: boolean
}) {
  const theme = useTheme()
  const option = useMemo(() => {
    const { axis, p } = axes(theme)
    const pal = palette(theme)
    const data: [number, number, number | '-'][] = []
    m.values.forEach((row, h) => row.forEach((v, c) => data.push([c, h, v === null ? '-' : v])))
    const flat = m.values.flat().filter((v): v is number => v !== null)
    const lo = min ?? (flat.length ? Math.min(...flat) : 0)
    const hi = max ?? (flat.length ? Math.max(...flat) : 1)
    const colLabel = (c: string) => (c.length === 10 ? c.slice(5) : c)
    return {
      grid: { left: 44, right: 12, top: 12, bottom: 70 },
      tooltip: {
        formatter: (pt: any) => {
          const [c, h, v] = pt.data
          return `<b>${m.columns[c]}</b>, ${String(h).padStart(2, '0')}:00–${String(h).padStart(2, '0')}:59 IST<br/>${v === '-' ? 'No data' : `${diverging && v > 0 ? '+' : ''}${fmtNum(v, 1)} ${unit}`}`
        },
      },
      xAxis: { type: 'category', data: m.columns.map(colLabel), ...axis, splitArea: { show: false } },
      yAxis: { type: 'category', data: m.hours.map(h => `${String(h).padStart(2, '0')}:00`), inverse: true, ...axis, name: 'Hour', nameLocation: 'start' },
      visualMap: {
        min: diverging ? -Math.max(Math.abs(lo), Math.abs(hi)) : lo, max: diverging ? Math.max(Math.abs(lo), Math.abs(hi)) : hi,
        calculable: true, orient: 'horizontal', left: 'center', bottom: 4, itemHeight: 160, itemWidth: 10,
        text: [`${fmtNum(diverging ? Math.max(Math.abs(lo), Math.abs(hi)) : hi, 0)} ${unit}`, `${fmtNum(diverging ? -Math.max(Math.abs(lo), Math.abs(hi)) : lo, 0)}`],
        textStyle: { color: p.text2, fontSize: 11 },
        inRange: { color: diverging ? pal.diverging : [...pal.seq].reverse().slice().reverse() },
        outOfRange: { color: pal.nodata },
      },
      series: [{
        type: 'heatmap', data, progressive: 0,
        itemStyle: { borderColor: pal.surface, borderWidth: m.columns.length > 40 ? 0 : 1, borderRadius: 2 },
        emphasis: { itemStyle: { borderColor: pal.text, borderWidth: 1 } },
      }],
      ...(highlight ? { graphic: [{ type: 'rect', left: 0, top: 0, shape: { width: 4, height: height }, style: { fill: pal.series[0] } }] } : {}),
    }
  }, [m, theme, min, max, diverging, unit, highlight, height])
  return <Chart option={option} height={height} name={name} ariaLabel={title} />
}
