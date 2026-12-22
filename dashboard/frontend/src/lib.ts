import { useEffect, useState } from 'react'

// Times from the API are IST wall-clock strings 'YYYY-MM-DDTHH:MM' (no zone). Format them without
// passing through the browser's time zone, so the screen always shows IST.
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

export function parts(s: string) {
  const [d, t = '00:00'] = s.split('T')
  const [y, m, day] = d.split('-').map(Number)
  return { y, m, day, t: t.slice(0, 5), dow: DOW[new Date(Date.UTC(y, m - 1, day)).getUTCDay()] }
}
export function fmtIST(s?: string | null, opts: { date?: boolean; time?: boolean; ist?: boolean } = {}) {
  if (!s) return '—'
  const { date = true, time = true, ist = true } = opts
  const p = parts(s)
  const out = [date ? `${p.day} ${MON[p.m - 1]} ${p.y}` : '', time ? p.t : ''].filter(Boolean).join(', ')
  return ist && time ? out + ' IST' : out
}
export function fmtShort(s: string) {
  const p = parts(s)
  return `${p.day} ${MON[p.m - 1]} ${p.t}`
}
export function fmtNum(v: number | null | undefined, nd = 0) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  return v.toLocaleString('en-IN', { minimumFractionDigits: nd, maximumFractionDigits: nd })
}
export const fmtMW = (v: number | null | undefined, nd?: number) =>
  v === null || v === undefined || !Number.isFinite(v) ? '—' : `${fmtNum(v, nd ?? (Math.abs(v) < 100 ? 1 : 0))} MW`
export const fmtPct = (v: number | null | undefined, nd = 1) => (v === null || v === undefined || !Number.isFinite(v) ? '—' : `${fmtNum(v, nd)}%`)

export function addDays(day: string, n: number) {
  const p = parts(day)
  const d = new Date(Date.UTC(p.y, p.m - 1, p.day + n))
  return d.toISOString().slice(0, 10)
}

// ---- theme
export type Theme = 'dark' | 'light'
export function getTheme(): Theme {
  return (document.documentElement.dataset.theme as Theme) || 'dark'
}
export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t
  localStorage.setItem('ogfs-theme', t)
  window.dispatchEvent(new Event('ogfs:theme'))
}
export function useTheme(): Theme {
  const [t, setT] = useState<Theme>(getTheme())
  useEffect(() => {
    const f = () => setT(getTheme())
    window.addEventListener('ogfs:theme', f)
    return () => window.removeEventListener('ogfs:theme', f)
  }, [])
  return t
}

/** Chart colours for the active theme (reference palette, both modes selected). */
export function palette(t: Theme) {
  const dark = t === 'dark'
  return {
    surface: dark ? '#191919' : '#ffffff',
    text: dark ? '#efefef' : '#191919',
    text2: dark ? '#9c9c9c' : '#666666',
    grid: dark ? '#2b2b2b' : '#e6e6e6',
    axis: dark ? '#4a4a4a' : '#c9c9c9',
    series: dark
      ? ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263']
      : ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
    // sequential blue (light->dark on light surface; reversed emphasis on dark so high = bright)
    seq: dark
      ? ['#0e3d7e', '#1757ac', '#2370cd', '#338ced', '#6aabf1', '#9dc8f7', '#cce3fd']
      : ['#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e'],
    diverging: dark ? ['#1757ac', '#519ced', '#383838', '#eb6263', '#b51f20'] : ['#1757ac', '#84b9f3', '#efefef', '#f39a9a', '#c42b2c'],
    nodata: dark ? '#3a3d42' : '#d5d7db',
  }
}

export const STATUS = {
  normal: { color: '#0aac23', label: 'Normal' },
  warning: { color: '#fbb315', label: 'Warning' },
  critical: { color: '#dc3c3d', label: 'Critical' },
  no_data: { color: '#8a8f98', label: 'No data' },
} as const
export type StatusKey = keyof typeof STATUS

export const QUALITY = {
  valid: { color: '#0aac23', label: 'Valid' },
  needs_review: { color: '#fbb315', label: 'Needs review' },
  rejected: { color: '#dc3c3d', label: 'Rejected' },
  no_data: { color: '#8a8f98', label: 'No data' },
} as const

export const LEVEL_LABEL: Record<string, string> = { tpcodl: 'Utility area', district: 'District', division: 'Division', substation: 'Substation' }
export const MODEL_LABEL: Record<string, string> = { naive: 'Seasonal naive (baseline)', linear: 'Linear (ridge)', gbm: 'Gradient boosting (tuned)', ensemble: 'Ensemble (ridge + boosting)', share: 'Share of division', best: 'Chosen model' }
/** every model the backend can produce, in display order (backend: forecast_store.MODELS) */
export const MODELS = ['naive', 'linear', 'gbm', 'ensemble', 'share']
export const KIND_LABEL: Record<string, string> = { capacity: 'Capacity', sudden_change: 'Sudden change', missing_data: 'Missing data', voltage: 'Voltage' }

export function useMedia(q: string) {
  const [m, setM] = useState(() => window.matchMedia(q).matches)
  useEffect(() => {
    const mq = window.matchMedia(q)
    const f = () => setM(mq.matches)
    mq.addEventListener('change', f)
    return () => mq.removeEventListener('change', f)
  }, [q])
  return m
}

export function hasWebGL() {
  try {
    const c = document.createElement('canvas')
    return !!(c.getContext('webgl2') || c.getContext('webgl'))
  } catch { return false }
}

export function toCSV(rows: Record<string, unknown>[], name: string) {
  if (!rows.length) return
  const cols = Object.keys(rows[0])
  const esc = (v: unknown) => { const s = v === null || v === undefined ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const csv = [cols.join(','), ...rows.map(r => cols.map(c => esc(r[c])).join(','))].join('\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
  a.download = name
  a.click()
}
