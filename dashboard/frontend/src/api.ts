// API client: same-origin cookies, CSRF double-submit header on every change.
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function csrf(): string {
  const m = document.cookie.match(/(?:^|; )ogfs_csrf=([^;]*)/)
  return m ? decodeURIComponent(m[1]) : ''
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const method = opts.method ?? (opts.body !== undefined || opts.form ? 'POST' : 'GET')
  const headers: Record<string, string> = {}
  if (method !== 'GET') headers['X-CSRF-Token'] = csrf()
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  const r = await fetch(path, {
    method, headers, credentials: 'same-origin',
    body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
  })
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try {
      const j = await r.json()
      if (typeof j.detail === 'string') msg = j.detail
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: any) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`).join('; ')
    } catch { /* not JSON */ }
    if (r.status === 401 && !path.startsWith('/api/auth/')) window.dispatchEvent(new Event('ogfs:unauthorized'))
    throw new ApiError(r.status, msg)
  }
  return r.json()
}

/** POST that returns a file (Excel / PDF) and saves it. */
export async function download(path: string, body: unknown, filename: string) {
  const r = await fetch(path, {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() }, body: JSON.stringify(body),
  })
  if (!r.ok) {
    let msg = r.statusText
    try { msg = (await r.json()).detail } catch { /* ignore */ }
    throw new ApiError(r.status, msg)
  }
  saveBlob(await r.blob(), filename)
}

export function saveBlob(blob: Blob, filename: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}

export function qs(params: Record<string, string | number | undefined | null>) {
  const p = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
  return p.length ? '?' + p.map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&') : ''
}

// ---- types (the subset the UI uses)
export type Role = 'admin' | 'operator' | 'viewer'
export interface User { id: number; email: string; name: string; role: Role; email_alerts: boolean; active?: boolean; last_login?: string }
export interface Provenance { source: string; updated?: string; quality?: string; forecast_run?: string; engine?: string }
export interface Loc {
  code: string; name: string; level: 'tpcodl' | 'district' | 'division' | 'substation'; parent: string | null
  district: string | null; lat: number | null; lon: number | null; capacity_mw: number | null; n_feeders: number
  quality: string; pct_complete: number | null; mapping_note: string; coord_source: string
}
export interface Alert {
  id: number; location_code: string; location_name: string; kind: string; severity: 'warning' | 'critical'
  status: 'new' | 'acknowledged' | 'resolved'; source: string; expected_time: string | null; value: number | null
  limit: number | null; unit: string; reason: string; first_seen: string; last_seen: string; condition_active: boolean
  ack_by: string | null; ack_at: string | null; resolved_by: string | null; resolved_at: string | null; note: string
}
