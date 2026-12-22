import * as echarts from 'echarts'
import { useEffect, useRef } from 'react'
import { palette, useTheme } from '../lib'

export type EOption = echarts.EChartsCoreOption

interface Props {
  option: EOption
  height?: number | string
  onClick?: (p: any) => void
  className?: string
  /** name used for the PNG export */
  name?: string
  ariaLabel: string
  chartRef?: (c: echarts.ECharts | null) => void
}

/** Thin ECharts wrapper: theme-aware defaults, resize, PNG export through the toolbox. */
export function Chart({ option, height = 300, onClick, className, name = 'chart', ariaLabel, chartRef }: Props) {
  const el = useRef<HTMLDivElement>(null)
  const inst = useRef<echarts.ECharts | null>(null)
  const theme = useTheme()
  const clickRef = useRef(onClick)
  clickRef.current = onClick

  useEffect(() => {
    if (!el.current) return
    const c = echarts.init(el.current, undefined, { renderer: 'canvas' })
    inst.current = c
    chartRef?.(c)
    c.on('click', (p: any) => clickRef.current?.(p))
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(el.current)
    return () => { ro.disconnect(); c.dispose(); inst.current = null; chartRef?.(null) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const c = inst.current
    if (!c) return
    const p = palette(theme)
    const base: EOption = {
      backgroundColor: 'transparent',
      color: p.series,
      textStyle: { color: p.text, fontFamily: 'Inter, Segoe UI, system-ui, sans-serif' },
      animationDuration: 300,
      toolbox: {
        right: 4, top: 0, iconStyle: { borderColor: p.text2 },
        feature: { saveAsImage: { title: 'Save PNG', name, backgroundColor: p.surface, pixelRatio: 2 } },
      },
      tooltip: {
        backgroundColor: theme === 'dark' ? '#23262b' : '#ffffff', borderColor: theme === 'dark' ? '#33373d' : '#e2e4e8',
        textStyle: { color: p.text, fontSize: 12 }, confine: true,
      },
      aria: { enabled: true, label: { description: ariaLabel } },
    }
    c.setOption({ ...base, ...option, toolbox: { ...(base.toolbox as object), ...((option as any).toolbox ?? {}) },
      tooltip: { ...(base.tooltip as object), ...((option as any).tooltip ?? {}) } }, { notMerge: true })
  }, [option, theme, name, ariaLabel])

  return <div ref={el} role="img" aria-label={ariaLabel} className={className} style={{ height, width: '100%' }} />
}

/** Common axis styling. */
export function axes(theme: 'dark' | 'light') {
  const p = palette(theme)
  const axis = { axisLine: { lineStyle: { color: p.axis } }, axisTick: { show: false }, axisLabel: { color: p.text2, fontSize: 11 },
    nameTextStyle: { color: p.text2, fontSize: 11 } }
  return { axis, split: { splitLine: { lineStyle: { color: p.grid } } }, p }
}
