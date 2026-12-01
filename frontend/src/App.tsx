import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  ChevronRight,
  History,
  LayoutDashboard,
  Plus,
  Settings as SettingsIcon,
  PanelLeftClose,
  PanelLeftOpen,
} from 'lucide-react'
import { lazy, Suspense, useEffect } from 'react'
import type { ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  Link,
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
} from 'react-router-dom'
import { useWorkspace } from './store/workspace'
import { useAccount } from './hooks/useSession'
import { ErrorBoundary } from './components/ErrorBoundary'
import { environmentLabel } from './services/api'
import Access from './pages/Access'
import NewResearch from './pages/NewResearch'
import Settings from './pages/Settings'
import System from './pages/System'
import Workspace from './pages/Workspace'

const ResearchDetail = lazy(() => import('./pages/ResearchDetail'))

function Private({ children }: { children: ReactNode }) {
  const user = useAccount((state) => state.user)
  const { pathname, search } = useLocation()
  if (!user)
    return (
      <Navigate
        to={`/sign-in?${new URLSearchParams({ next: pathname + search })}`}
        replace
      />
    )
  return children
}

export default function App() {
  const { compactNavigation, toggleNavigation } = useWorkspace()
  const location = useLocation()
  const user = useAccount((state) => state.user)
  const cache = useQueryClient()
  useEffect(() => {
    if (!user) cache.removeQueries({ queryKey: ['private'] })
  }, [cache, user])
  const labels: Record<string, string> = {
    '/': 'Overview',
    '/system': 'System status',
    '/research': 'History',
    '/research/new': 'New research',
    '/settings': 'Settings',
    '/sign-in': 'Sign in',
    '/register': 'Create account',
  }
  return (
    <div className={`app-shell ${compactNavigation ? 'compact-nav' : ''}`}>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="sidebar">
        <Link to="/" className="brand" aria-label="ThinkMesh home">
          <img src="/thinkmesh.svg" alt="" width={34} height={34} />
          <span>
            ThinkMesh<span className="brand-period">.</span>
          </span>
        </Link>
        <div className="workspace-switch">
          <span className="workspace-avatar">T</span>
          <div>
            <strong>Personal workspace</strong>
            <span>{environmentLabel}</span>
          </div>
          <ChevronRight size={15} />
        </div>
        <span className="nav-caption">WORKSPACE</span>
        <nav aria-label="Main navigation">
          <NavLink to="/" end title="Overview">
            <LayoutDashboard size={18} />
            <span>Overview</span>
          </NavLink>
          <NavLink
            to="/research/new"
            aria-label="New research"
            title="New research"
          >
            <Plus size={18} />
            <span>New research</span>
          </NavLink>
          <NavLink to="/research" end aria-label="History" title="History">
            <History size={18} />
            <span>History</span>
          </NavLink>
          <NavLink to="/system" title="System status">
            <Activity size={18} />
            <span>System status</span>
          </NavLink>
          <NavLink to="/settings" aria-label="Settings" title="Settings">
            <SettingsIcon size={18} />
            <span>Settings</span>
          </NavLink>
        </nav>
        <div className="sidebar-bottom">
          <div className="build-tag">
            <span className="build-number">06</span>
            <div>
              <strong>Research workspace</strong>
              <span>{environmentLabel} build</span>
            </div>
          </div>
          <button
            className="collapse-button"
            onClick={toggleNavigation}
            aria-label={
              compactNavigation ? 'Expand navigation' : 'Collapse navigation'
            }
            title={
              compactNavigation ? 'Expand navigation' : 'Collapse navigation'
            }
          >
            {compactNavigation ? (
              <PanelLeftOpen size={18} />
            ) : (
              <PanelLeftClose size={18} />
            )}
            <span>Collapse sidebar</span>
          </button>
        </div>
      </aside>
      <div className="main-shell">
        <div className="topbar">
          <div className="breadcrumbs">
            <span>Workspace</span>
            <ChevronRight size={13} />
            <strong>{labels[location.pathname] ?? 'Research session'}</strong>
          </div>
          <div className="topbar-right">
            <span className="environment-badge">
              <span /> {environmentLabel}
            </span>
            {user ? (
              <Link
                to="/settings"
                className="account-link"
                title="Account settings"
              >
                {user.email}
              </Link>
            ) : (
              <Link to="/sign-in" className="account-link">
                Sign in
              </Link>
            )}
          </div>
        </div>
        <main id="main" className="main-content">
          <ErrorBoundary key={location.pathname}>
            <Routes>
              <Route
                path="/"
                element={<Workspace key={user?.id ?? 'guest'} />}
              />
              <Route path="/system" element={<System />} />
              <Route path="/sign-in" element={<Access key="login" />} />
              <Route
                path="/register"
                element={<Access key="register" register />}
              />
              <Route
                path="/settings"
                element={
                  <Private>
                    <Settings />
                  </Private>
                }
              />
              <Route
                path="/research"
                element={
                  <Private>
                    <Workspace history key={user?.id} />
                  </Private>
                }
              />
              <Route
                path="/research/new"
                element={
                  <Private>
                    <NewResearch />
                  </Private>
                }
              />
              <Route
                path="/research/:id"
                element={
                  <Private>
                    <Suspense
                      fallback={<p role="status">Loading session...</p>}
                    >
                      <ResearchDetail />
                    </Suspense>
                  </Private>
                }
              />
              <Route
                path="*"
                element={
                  <div className="not-found">
                    <span className="eyebrow">404</span>
                    <h1>Page not found.</h1>
                    <Link to="/">
                      <ArrowLeft size={16} /> Back to workspace{' '}
                      <ArrowUpRight size={16} />
                    </Link>
                  </div>
                }
              />
            </Routes>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  )
}
