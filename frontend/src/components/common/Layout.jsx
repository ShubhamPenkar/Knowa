import React, { useCallback, useEffect, useState } from 'react'
import { Outlet, Link, useLocation } from 'react-router-dom'
import {
  Home,
  Briefcase,
  Users,
  Split,
  CalendarCheck,
  ChevronDown,
  FlaskConical,
  Database,
  Activity,
  FolderKanban,
  Settings,
  LogOut,
  Menu,
  X,
} from 'lucide-react'
import { useAuth } from '../../context/AuthContext'
import { useViewMode } from '../../context/ViewModeContext'

const MAIN = [
  { path: '/', label: 'Home', icon: Home },
  { path: '/customers', label: 'Who to contact', icon: Users },
  { path: '/follow-ups', label: 'Follow-ups', icon: CalendarCheck },
  { path: '/results', label: 'Did it work?', icon: Split },
]

const MORE = [
  { path: '/projects', label: 'Predictions', icon: FolderKanban },
  { path: '/datasets', label: 'Data files', icon: Database },
  { path: '/cases', label: 'Past customers', icon: Briefcase },
  { path: '/whatif', label: 'What if…', icon: FlaskConical },
  { path: '/monitoring', label: 'Accuracy', icon: Activity },
]

const isAt = (path, current) => (path === '/' ? current === '/' : current.startsWith(path))

function Layout() {
  const location = useLocation()
  const { user, organization, logout, token } = useAuth()
  const { plainEnglish, setPlainEnglish } = useViewMode()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [dueCount, setDueCount] = useState(0)

  const inMore = MORE.some((item) => isAt(item.path, location.pathname))
  const [moreOpen, setMoreOpen] = useState(inMore)

  useEffect(() => {
    if (inMore) setMoreOpen(true)
  }, [inMore])

  const fetchDueBadge = useCallback(async () => {
    if (!token) {
      setDueCount(0)
      return
    }
    try {
      const res = await fetch('/api/projects/decisions/portfolio?limit=1', {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!res.ok) return
      const data = await res.json()
      const overdue = Number(data?.counts?.overdue || 0)
      const dueNow = Number(data?.counts?.due_now || 0)
      setDueCount(overdue + dueNow)
    } catch {
      /* badge is best-effort */
    }
  }, [token])

  useEffect(() => {
    fetchDueBadge()
  }, [fetchDueBadge, location.pathname])

  const navLink = (item, onNavigate) => {
    const active = isAt(item.path, location.pathname)
    const Icon = item.icon
    return (
      <Link
        key={item.path}
        to={item.path}
        onClick={onNavigate}
        aria-current={active ? 'page' : undefined}
        className={`px-3 py-2.5 text-sm rounded-control transition-colors flex items-center gap-2.5 ${
          active ? 'text-ink font-semibold bg-mist/60' : 'text-muted font-medium hover:text-ink hover:bg-mist/30'
        }`}
      >
        <Icon size={17} className={`shrink-0 ${active ? 'text-teal' : ''}`} aria-hidden="true" />
        <span className="flex-1">{item.label}</span>
        {item.path === '/follow-ups' && dueCount > 0 && (
          <span
            className="badge bg-coral-soft border border-coral/30 text-coral tabular-nums"
            title={`${dueCount} due`}
          >
            {dueCount > 99 ? '99+' : dueCount}
          </span>
        )}
      </Link>
    )
  }

  const nav = (onNavigate) => (
    <nav className="flex flex-col gap-0.5" aria-label="Primary">
      {MAIN.map((item) => navLink(item, onNavigate))}
      <button
        type="button"
        onClick={() => setMoreOpen((v) => !v)}
        aria-expanded={moreOpen}
        className="mt-5 px-3 py-2 text-sm text-muted hover:text-ink flex items-center justify-between rounded-control"
      >
        More tools
        <ChevronDown size={15} className={`transition-transform ${moreOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
      </button>
      {moreOpen && (
        <>
          {MORE.map((item) => navLink(item, onNavigate))}
          <label className="px-3 py-2 text-xs text-muted flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={!plainEnglish}
              onChange={(e) => setPlainEnglish(!e.target.checked)}
            />
            Use technical terms
          </label>
        </>
      )}
    </nav>
  )

  const userInitials = (user?.name || user?.email || 'U')
    .slice(0, 2)
    .toUpperCase()

  return (
    <div className="min-h-screen flex bg-paper">
      <aside className="hidden lg:flex w-[16rem] shrink-0 flex-col border-r border-mist bg-paper relative z-10">
        <div className="px-5 pt-7 pb-4">
          <Link to="/" className="block group">
            <div className="flex items-center gap-2">
              <span className="font-display text-[1.65rem] font-semibold tracking-tight leading-none text-ink group-hover:text-teal transition-colors">
                KNOWA
              </span>
              <span className="h-1.5 w-1.5 rounded-full bg-teal shadow-[0_0_6px_rgba(0,200,180,0.8)]" />
            </div>
            <span className="block mt-2 text-[11px] text-muted tracking-wide truncate max-w-[11rem]">
              {organization?.name || ''}
            </span>
          </Link>
        </div>

        <div className="px-3 flex-1 overflow-y-auto">
          {nav()}
        </div>

        <div className="m-3 mt-auto p-3 border border-mist/70 rounded-control bg-surface/50">
          <Link
            to="/settings"
            className="flex items-center gap-2.5 rounded-control hover:bg-mist/30 transition-colors p-1"
            title="Open settings"
          >
            <div className="w-8 h-8 rounded-full bg-teal-soft border border-teal/40 flex items-center justify-center text-xs font-bold text-teal shrink-0">
              {userInitials}
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-xs font-semibold text-ink truncate leading-tight">{user?.name || 'User'}</div>
              <div className="text-[11px] text-muted truncate">{user?.email}</div>
            </div>
          </Link>
          <div className="mt-2 pt-2 border-t border-mist/60 flex items-center justify-between text-xs">
            <Link
              to="/settings"
              className="inline-flex items-center gap-1 text-[11px] font-medium text-muted hover:text-teal transition-colors"
            >
              <Settings size={12} />
              Settings
            </Link>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-muted hover:text-coral transition-colors"
            >
              <LogOut size={12} />
              Sign out
            </button>
          </div>
        </div>
      </aside>

      {/* Mobile Top Header */}
      <div className="lg:hidden fixed inset-x-0 top-0 z-40 bg-paper/95 backdrop-blur-sm border-b border-mist">
        <div className="flex items-center justify-between px-4 h-14">
          <Link to="/" className="flex items-center gap-2 font-display text-lg font-semibold tracking-tight text-ink">
            <span>KNOWA</span>
            <span className="h-1.5 w-1.5 rounded-full bg-teal shadow-[0_0_6px_rgba(0,200,180,0.8)]" />
          </Link>
          
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="px-3 py-1.5 text-sm border border-mist text-ink rounded-control inline-flex items-center gap-2"
              onClick={() => setMobileOpen((v) => !v)}
              aria-expanded={mobileOpen}
              aria-controls="mobile-nav"
            >
              {mobileOpen ? <X size={16} /> : <Menu size={16} />}
              <span>Menu</span>
              {dueCount > 0 && (
                <span className="badge bg-coral-soft border border-coral/30 text-coral tabular-nums">
                  {dueCount > 99 ? '99+' : dueCount}
                </span>
              )}
            </button>
          </div>
        </div>
        {mobileOpen && (
          <div id="mobile-nav" className="px-3 pb-4 border-t border-mist bg-paper">
            {nav(() => setMobileOpen(false))}
            <div className="mt-3 pt-3 border-t border-mist/60 flex items-center justify-between px-2">
              <Link
                to="/settings"
                onClick={() => setMobileOpen(false)}
                className="inline-flex items-center gap-1.5 text-sm text-teal font-medium"
              >
                <Settings size={14} />
                Settings
              </Link>
              <button
                type="button"
                onClick={logout}
                className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-coral"
              >
                <LogOut size={14} />
                Sign out
              </button>
            </div>
          </div>
        )}
      </div>

      <main className="relative flex-1 min-h-screen overflow-auto bg-paper pt-14 lg:pt-0">
        <div
          className="pointer-events-none absolute inset-0 shell-stage"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.22] stage-grid"
          aria-hidden="true"
        />
        <div className="relative z-[1] min-h-full">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

export default Layout
