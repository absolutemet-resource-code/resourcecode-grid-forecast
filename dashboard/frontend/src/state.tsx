import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, type Loc, type Role, type User } from './api'
import { addDays } from './lib'

// ---------------------------------------------------------------- auth
interface AuthCtx { user: User | null; loading: boolean; refresh: () => void; can: (r: Role) => boolean }
const AuthContext = createContext<AuthCtx>({ user: null, loading: true, refresh: () => {}, can: () => false })
const RANK: Record<Role, number> = { viewer: 0, operator: 1, admin: 2 }

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['me'], queryFn: () => api<User>('/api/auth/me'), retry: false, staleTime: 60_000 })
  useEffect(() => {
    const f = () => qc.setQueryData(['me'], null)
    window.addEventListener('ogfs:unauthorized', f)
    return () => window.removeEventListener('ogfs:unauthorized', f)
  }, [qc])
  const user = q.isError ? null : (q.data ?? null)
  const value = useMemo<AuthCtx>(() => ({
    user, loading: q.isLoading,
    refresh: () => qc.invalidateQueries({ queryKey: ['me'] }),
    // the UI only hides controls; the API enforces every role check itself
    can: (r: Role) => !!user && RANK[user.role] >= RANK[r],
  }), [user, q.isLoading, qc])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
export const useAuth = () => useContext(AuthContext)

// ---------------------------------------------------------------- meta + locations
export interface Meta {
  data_start: string; latest: string; timezone: string; horizons: string[]
  provenance: { source: string; updated?: string; forecast_run?: string; engine?: string }
  forecast: { engine?: string; run_at?: string; origin?: string; splits?: any; weather?: string; models?: Record<string, string>; skipped_rejected?: string[]; outages?: string; gbm_params?: Record<string, number | string> }
  thresholds: Record<string, number>
}
export function useMeta() {
  return useQuery({ queryKey: ['meta'], queryFn: () => api<Meta>('/api/meta'), staleTime: 60_000 })
}
export function useLocations() {
  return useQuery({ queryKey: ['locations'], queryFn: () => api<Loc[]>('/api/locations'), staleTime: 60_000 })
}

// ---------------------------------------------------------------- shared filters
export interface Filters { location: string; horizon: '24h' | '7d'; start: string; end: string }
interface FilterCtx extends Filters { set: (p: Partial<Filters>) => void; ready: boolean }
const FilterContext = createContext<FilterCtx | null>(null)

export function FilterProvider({ children }: { children: ReactNode }) {
  const meta = useMeta()
  const [f, setF] = useState<Filters>(() => {
    try { return { location: 'TPCODL', horizon: '24h', start: '', end: '', ...JSON.parse(sessionStorage.getItem('ogfs-filters') || '{}') } }
    catch { return { location: 'TPCODL', horizon: '24h', start: '', end: '' } }
  })
  useEffect(() => {
    if (meta.data && (!f.end || !f.start)) {
      const end = meta.data.latest.slice(0, 10)
      setF(x => ({ ...x, end, start: addDays(end, -6) }))
    }
  }, [meta.data, f.end, f.start])
  useEffect(() => { sessionStorage.setItem('ogfs-filters', JSON.stringify(f)) }, [f])
  const value = useMemo(() => ({ ...f, ready: !!f.start && !!f.end, set: (p: Partial<Filters>) => setF(x => ({ ...x, ...p })) }), [f])
  return <FilterContext.Provider value={value}>{children}</FilterContext.Provider>
}
export function useFilters() {
  const c = useContext(FilterContext)
  if (!c) throw new Error('FilterProvider missing')
  return c
}
/** API end-of-day for the 'end' date filter. */
export const endOfDay = (d: string) => `${d}T23:45`
