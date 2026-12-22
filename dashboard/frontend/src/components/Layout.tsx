import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity, BarChart3, Bell, Box, ClipboardCheck, Columns3, Gauge, LogOut, Menu, Moon, Radio, Settings, ShieldAlert, Sun, Upload, X,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { fmtIST, setTheme, useTheme } from '../lib'
import { useAuth, useMeta } from '../state'

const NAV = [
  { to: '/', label: 'Dashboard', icon: Gauge },
  { to: '/forecast', label: 'Forecast & models', icon: Activity },
  { to: '/analytics', label: 'Load patterns', icon: BarChart3 },
  { to: '/3d', label: '3D views', icon: Box },
  { to: '/compare', label: 'Comparison sheet', icon: Columns3 },
  { to: '/alerts', label: 'Alerts', icon: ShieldAlert },
  { to: '/quality', label: 'Data quality', icon: ClipboardCheck },
  { to: '/live', label: 'Live forecast (today)', icon: Radio },
  { to: '/upload', label: 'Data upload', icon: Upload, role: 'admin' as const },
  { to: '/admin', label: 'Administration', icon: Settings, role: 'admin' as const },
]

export function Layout({ children }: { children: ReactNode }) {
  const { user, can } = useAuth()
  const meta = useMeta()
  const theme = useTheme()
  const [open, setOpen] = useState(false)
  const qc = useQueryClient()
  const nav = useNavigate()
  const logout = useMutation({
    mutationFn: () => api('/api/auth/logout', { method: 'POST' }),
    onSettled: () => { qc.clear(); nav('/login') },
  })
  return (
    <div className="flex h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-s1 focus:p-2">Skip to content</a>
      <aside className={`fixed inset-y-0 left-0 z-40 w-60 shrink-0 border-r border-line bg-s1 transition-transform lg:static lg:translate-x-0 ${open ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex h-14 items-center justify-between gap-2 border-b border-line px-4">
          <div className="leading-tight">
            <div className="text-sm font-semibold">Odisha Grid</div>
            <div className="text-[11px] text-t2">Forecasting System</div>
          </div>
          <button className="lg:hidden" aria-label="Close menu" onClick={() => setOpen(false)}><X size={18} /></button>
        </div>
        <nav aria-label="Main" className="flex flex-col gap-0.5 p-2">
          {NAV.filter(n => !n.role || can(n.role)).map(n => (
            <NavLink key={n.to} to={n.to} end={n.to === '/'} onClick={() => setOpen(false)}
              className={({ isActive }) => `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm ${isActive ? 'bg-accent/15 font-medium text-t1' : 'text-t2 hover:bg-s2 hover:text-t1'}`}>
              <n.icon size={17} aria-hidden /> {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="absolute bottom-0 w-full border-t border-line p-3 text-[11px] text-t2">
          Weather: Open-Meteo (CC BY 4.0) · Boundaries: geoBoundaries (ODbL) · Hackathon data: keep private
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-s1 px-3 sm:px-5">
          <button className="lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu size={20} /></button>
          <div className="min-w-0 flex-1 truncate text-sm">
            <span className="text-t2">Latest data: </span>
            <span className="tabular font-semibold">{meta.data ? fmtIST(meta.data.latest) : '…'}</span>
            <span className="ml-3 hidden text-t2 md:inline">All times IST</span>
          </div>
          <Notifications />
          <button className="btn btn-sm" aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
            onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
            {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          <div className="hidden text-right text-xs leading-tight sm:block">
            <div className="font-medium">{user?.name}</div>
            <div className="capitalize text-t2">{user?.role}</div>
          </div>
          <button className="btn btn-sm" onClick={() => logout.mutate()} aria-label="Sign out"><LogOut size={16} /></button>
        </header>
        <main id="main" className="min-w-0 flex-1 overflow-y-auto p-3 sm:p-5">{children}</main>
      </div>
    </div>
  )
}

function Notifications() {
  const [open, setOpen] = useState(false)
  const qc = useQueryClient()
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['notifications'], queryFn: () => api<any>('/api/notifications?limit=30'), refetchInterval: 30_000 })
  const read = useMutation({
    mutationFn: (body: any) => api('/api/notifications/read', { body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['notifications'] }),
  })
  const n = q.data?.unread ?? 0
  return (
    <div className="relative">
      <button className="btn btn-sm relative" aria-label={`Notifications, ${n} unread`} aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <Bell size={16} />
        {n > 0 && <span className="absolute -right-1.5 -top-1.5 rounded-full bg-crit px-1.5 text-[10px] font-bold text-white">{n > 99 ? '99+' : n}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-[min(92vw,380px)] rounded-xl border border-line bg-s1 shadow-2xl">
          <div className="flex items-center justify-between border-b border-line px-3 py-2 text-sm">
            <span className="font-semibold">Notifications</span>
            <button className="text-xs text-accent" onClick={() => read.mutate({ all: true })}>Mark all read</button>
          </div>
          <ul className="max-h-96 overflow-y-auto">
            {(q.data?.items ?? []).map((it: any) => (
              <li key={it.id}>
                <button className={`block w-full border-b border-line px-3 py-2 text-left text-xs hover:bg-s2 ${it.read ? 'text-t2' : 'text-t1'}`}
                  onClick={() => { read.mutate({ ids: [it.id] }); setOpen(false); nav(`/alerts?focus=${it.alert_id}`) }}>
                  <span className="font-semibold" style={{ color: it.severity === 'critical' ? '#dc3c3d' : '#fbb315' }}>
                    {it.severity === 'critical' ? '▲ CRITICAL' : '! WARNING'}
                  </span> {it.message.replace(/^(CRITICAL|WARNING): /, '')}
                  <div className="mt-0.5 text-t2">{it.created_at?.replace('T', ' ')} UTC</div>
                </button>
              </li>
            ))}
            {!q.data?.items?.length && <li className="p-4 text-center text-xs text-t2">No notifications.</li>}
          </ul>
        </div>
      )}
    </div>
  )
}
