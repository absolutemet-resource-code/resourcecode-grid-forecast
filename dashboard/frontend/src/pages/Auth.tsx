import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Zap } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { ErrorState, Notice } from '../components/ui'

function Shell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center p-4">
      <div className="w-full max-w-sm rounded-2xl border border-line bg-s1 p-6 shadow-xl">
        <div className="mb-5 flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent text-white"><Zap size={22} aria-hidden /></span>
          <div><div className="font-semibold">Odisha Grid Forecasting System</div><div className="text-xs text-t2">{title}</div></div>
        </div>
        {children}
      </div>
    </div>
  )
}

export function Login() {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const m = useMutation({
    mutationFn: () => api('/api/auth/login', { body: { email, password } }),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ['me'] }); nav('/') },
  })
  return (
    <Shell title="Sign in">
      <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); m.mutate() }}>
        <label className="flex flex-col gap-1 text-sm">User ID or e-mail<input className="input" type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} required value={email} onChange={e => setEmail(e.target.value)} /></label>
        <label className="flex flex-col gap-1 text-sm">Password<input className="input" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></label>
        {m.isError && <ErrorState error={m.error} />}
        <button className="btn btn-primary justify-center" disabled={m.isPending}>{m.isPending ? 'Signing in…' : 'Sign in'}</button>
        <Link to="/forgot-password" className="text-center text-sm text-accent">Forgot password?</Link>
      </form>
    </Shell>
  )
}

export function Forgot() {
  const [email, setEmail] = useState('')
  const m = useMutation({ mutationFn: () => api<any>('/api/auth/password/forgot', { body: { email } }) })
  return (
    <Shell title="Reset your password">
      <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); m.mutate() }}>
        <label className="flex flex-col gap-1 text-sm">E-mail<input className="input" type="email" required value={email} onChange={e => setEmail(e.target.value)} /></label>
        {m.data && <Notice>{m.data.message}</Notice>}
        {m.isError && <ErrorState error={m.error} />}
        <button className="btn btn-primary justify-center" disabled={m.isPending}>Send reset link</button>
        <Link to="/login" className="text-center text-sm text-accent">Back to sign in</Link>
      </form>
    </Shell>
  )
}

export function Reset() {
  const [params] = useSearchParams()
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const m = useMutation({ mutationFn: () => api<any>('/api/auth/password/reset', { body: { token: params.get('token') ?? '', password: pw } }) })
  return (
    <Shell title="Choose a new password">
      {m.isSuccess ? <><Notice>{m.data.message}</Notice><Link to="/login" className="btn btn-primary mt-3 justify-center">Sign in</Link></> : (
        <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); if (pw === pw2) m.mutate() }}>
          <label className="flex flex-col gap-1 text-sm">New password (10+ characters, letters and numbers)<input className="input" type="password" minLength={10} autoComplete="new-password" required value={pw} onChange={e => setPw(e.target.value)} /></label>
          <label className="flex flex-col gap-1 text-sm">Repeat it<input className="input" type="password" autoComplete="new-password" required value={pw2} onChange={e => setPw2(e.target.value)} /></label>
          {pw2 && pw !== pw2 && <p className="text-sm text-crit">The passwords do not match.</p>}
          {m.isError && <ErrorState error={m.error} />}
          <button className="btn btn-primary justify-center" disabled={m.isPending || pw !== pw2}>Set password</button>
        </form>
      )}
    </Shell>
  )
}
