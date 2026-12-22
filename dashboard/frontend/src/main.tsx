import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, StrictMode, Suspense, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { ApiError } from './api'
import { ErrorBoundary } from './components/ErrorBoundary'
import { Layout } from './components/Layout'
import { Skeleton, Spinner } from './components/ui'
import './index.css'
import { Forgot, Login, Reset } from './pages/Auth'
import Dashboard from './pages/Dashboard'
import { AuthProvider, FilterProvider, useAuth } from './state'

const saved = localStorage.getItem('ogfs-theme')
if (saved === 'light' || saved === 'dark') document.documentElement.dataset.theme = saved

const Forecast = lazy(() => import('./pages/Forecast'))
const Analytics = lazy(() => import('./pages/Analytics'))
const ThreeD = lazy(() => import('./pages/ThreeD'))
const Compare = lazy(() => import('./pages/Compare'))
const Alerts = lazy(() => import('./pages/Alerts'))
const Quality = lazy(() => import('./pages/Quality'))
const Live = lazy(() => import('./pages/Live'))
const Upload = lazy(() => import('./pages/Upload'))
const Admin = lazy(() => import('./pages/Admin'))

const qc = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2 },
  },
})

function Protected({ children, role }: { children: ReactNode; role?: 'admin' | 'operator' }) {
  const { user, loading, can } = useAuth()
  const loc = useLocation()
  if (loading) return <div className="flex h-full items-center justify-center"><Spinner /></div>
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  if (role && !can(role)) return <Layout><p className="text-t2">This page needs the {role} role.</p></Layout>
  return <FilterProvider><Layout><ErrorBoundary key={loc.pathname}><Suspense fallback={<Skeleton h={400} />}>{children}</Suspense></ErrorBoundary></Layout></FilterProvider>
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/forgot-password" element={<Forgot />} />
            <Route path="/reset-password" element={<Reset />} />
            <Route path="/" element={<Protected><Dashboard /></Protected>} />
            <Route path="/forecast" element={<Protected><Forecast /></Protected>} />
            <Route path="/analytics" element={<Protected><Analytics /></Protected>} />
            <Route path="/3d" element={<Protected><ThreeD /></Protected>} />
            <Route path="/compare" element={<Protected><Compare /></Protected>} />
            <Route path="/alerts" element={<Protected><Alerts /></Protected>} />
            <Route path="/quality" element={<Protected><Quality /></Protected>} />
            <Route path="/live" element={<Protected><Live /></Protected>} />
            <Route path="/upload" element={<Protected role="admin"><Upload /></Protected>} />
            <Route path="/admin" element={<Protected role="admin"><Admin /></Protected>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
)
