import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRight,
  Clock,
  AlertTriangle,
  CheckCircle2,
  Target,
  CalendarCheck,
  Database,
  Briefcase,
  Plus,
  Sparkles,
  AlertCircle,
  TrendingUp,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useViewMode } from '../context/ViewModeContext'
import OrgHealthStrip from '../components/common/OrgHealthStrip'
import { getLastProjectId } from '../lib/lastProject'
import { Badge } from '../components/ui/Badge'
import { EmptyState } from '../components/ui/EmptyState'
import { SkeletonCard, SkeletonStat } from '../components/ui/Skeleton'

export default function Home() {
  const { token, organization, user } = useAuth()
  const { plainEnglish, term } = useViewMode()
  const [projects, setProjects] = useState([])
  const [portfolio, setPortfolio] = useState(null)
  const [loading, setLoading] = useState(true)
  const [dueAttention, setDueAttention] = useState(0)
  const [handoffOpen, setHandoffOpen] = useState(false)

  useEffect(() => {
    if (!token) {
      setLoading(false)
      return
    }
    let cancelled = false
    ;(async () => {
      try {
        const [projRes, healthRes, portRes] = await Promise.all([
          fetch('/api/projects', {
            headers: { Authorization: `Bearer ${token}` },
          }),
          fetch('/api/projects/org-health', {
            headers: { Authorization: `Bearer ${token}` },
          }),
          fetch('/api/projects/decisions/portfolio?limit=10', {
            headers: { Authorization: `Bearer ${token}` },
          }),
        ])
        if (cancelled) return
        if (projRes.ok) {
          setProjects(await projRes.json())
        }
        if (healthRes.ok) {
          const health = await healthRes.json()
          const due = Number(health?.counts?.due_attention || 0)
          setDueAttention(due)
          let pendingHandoff = false
          try {
            pendingHandoff = sessionStorage.getItem('knowa.postLoginHandoff') === '1'
          } catch {
            /* ignore */
          }
          if (pendingHandoff && due > 0) {
            setHandoffOpen(true)
          } else if (pendingHandoff && due === 0) {
            try {
              sessionStorage.removeItem('knowa.postLoginHandoff')
            } catch {
              /* ignore */
            }
          }
        }
        if (portRes.ok) {
          setPortfolio(await portRes.json())
        }
      } catch (err) {
        console.error('Error loading executive home:', err)
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [token])

  const readyProjects = useMemo(
    () => projects.filter((p) => p.status === 'ready' || p.status === 'trained'),
    [projects]
  )

  const lastId = getLastProjectId()
  const primaryProjectId =
    (lastId && readyProjects.some((p) => p.id === lastId) && lastId) ||
    readyProjects[0]?.id ||
    null

  const hasReady = readyProjects.length > 0
  const greetingName = user?.name?.split(' ')[0]

  const dismissHandoff = () => {
    setHandoffOpen(false)
    try {
      sessionStorage.removeItem('knowa.postLoginHandoff')
    } catch {
      /* ignore */
    }
  }

  const urgentDecisions = useMemo(() => {
    return [...(portfolio?.overdue || []), ...(portfolio?.due_now || [])].slice(0, 4)
  }, [portfolio])

  return (
    <div className="page">
      {/* Alert Banner for Overdue Commitments */}
      {handoffOpen && dueAttention > 0 && (
        <div
          className="mb-6 border border-coral/35 bg-coral-soft/50 px-5 py-4 flex flex-wrap items-center justify-between gap-4 rounded-control"
          role="status"
        >
          <div className="flex items-center gap-3">
            <span className="h-2.5 w-2.5 rounded-full bg-coral animate-ping" />
            <p className="text-sm font-medium text-ink">
              <span className="font-semibold text-coral tabular-nums">{dueAttention}</span> decision
              {dueAttention === 1 ? '' : 's'} require scheduled follow-up check-ins right now.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Link
              to="/follow-ups"
              className="btn-primary text-xs py-1.5 px-3"
              onClick={dismissHandoff}
            >
              Open Decision Ledger
            </Link>
            <button
              type="button"
              className="btn-ghost text-xs py-1.5 px-3"
              onClick={dismissHandoff}
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Executive Command Hero */}
      <header className="decision-hero mb-8">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div className="max-w-2xl">
            <div className="flex items-center gap-2 mb-2">
              <span className="page-kicker mb-0 flex items-center gap-1.5">
                <Sparkles size={12} className="text-teal" />
                {plainEnglish ? 'Business Priority Center' : 'Executive Command Center'}
              </span>
              <span className="text-muted text-xs">·</span>
              <span className="text-xs text-muted font-mono">{organization?.name || 'Workspace'}</span>
            </div>
            <h1 className="page-title">
              {greetingName ? `Good day, ${greetingName}.` : 'Decision Intelligence Overview'}
            </h1>
            <p className="page-sub mt-2 text-base text-muted">
              {plainEnglish
                ? 'See who to contact, what is due for a check-in, and whether contacting people is helping.'
                : 'Who to contact, which check-ins are due, and whether contact is helping.'}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {hasReady ? (
              <>
                <Link
                  to={primaryProjectId ? `/customers?project=${primaryProjectId}` : '/customers'}
                  className="btn-primary inline-flex items-center gap-2"
                >
                  <Briefcase size={15} />
                  <span>See who to contact</span>
                  <ArrowRight size={14} />
                </Link>
                <Link to="/follow-ups" className="btn-secondary inline-flex items-center gap-2">
                  <CalendarCheck size={15} />
                  <span>{plainEnglish ? 'Action History' : 'Decision Ledger'}</span>
                </Link>
              </>
            ) : (
              <>
                <Link to="/projects" className="btn-primary inline-flex items-center gap-2">
                  <Plus size={15} />
                  <span>{plainEnglish ? 'Create New Project' : 'Start New Objective'}</span>
                  <ArrowRight size={14} />
                </Link>
                <Link to="/datasets" className="btn-secondary inline-flex items-center gap-2">
                  <Database size={15} />
                  <span>Explore Data</span>
                </Link>
              </>
            )}
          </div>
        </div>

        {/* Real counts only */}
        <div className="mt-8 pt-6 border-t border-mist/80 grid grid-cols-2 md:grid-cols-3 gap-4">
          <div className="p-3 rounded-control bg-paper/40 border border-mist/50">
            <div className="flex items-center justify-between">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-muted flex items-center gap-1.5">
                <Target size={12} className="text-teal" />
                {plainEnglish ? 'Active Projects' : 'Active Objectives'}
              </div>
            </div>
            <div className="mt-1 font-display text-2xl font-bold text-ink">
              {loading ? '…' : projects.length}
            </div>
            <div className="text-xs text-teal mt-0.5">
              {plainEnglish ? `${readyProjects.length} ready to predict` : `${readyProjects.length} ready for inference`}
            </div>
          </div>

          <div className="p-3 rounded-control bg-paper/40 border border-mist/50">
            <div className="flex items-center justify-between">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-muted flex items-center gap-1.5">
                <Clock size={12} className={dueAttention > 0 ? 'text-coral' : 'text-teal'} />
                {plainEnglish ? 'Actions Due for Check-In' : 'Follow-ups Due'}
              </div>
            </div>
            <div className={`mt-1 font-display text-2xl font-bold ${dueAttention > 0 ? 'text-coral' : 'text-ink'}`}>
              {loading ? '…' : dueAttention}
            </div>
            <div className="text-xs text-muted mt-0.5">
              {dueAttention > 0 ? 'Review check-ins today' : 'All check-ins up to date'}
            </div>
          </div>

          <div className="p-3 rounded-control bg-paper/40 border border-mist/50">
            <div className="flex items-center justify-between">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-muted flex items-center gap-1.5">
                <CalendarCheck size={12} className="text-teal" />
                {plainEnglish ? 'Committed Actions' : 'Tracked Decisions'}
              </div>
            </div>
            <div className="mt-1 font-display text-2xl font-bold text-ink">
              {loading ? '…' : portfolio?.counts?.total ?? '0'}
            </div>
            <div className="text-xs text-muted mt-0.5">
              {portfolio?.counts?.with_outcome ?? 0} with an outcome recorded
            </div>
          </div>
        </div>
      </header>

      {/* Decision Ledger Priority Queue — What needs attention right now */}
      {urgentDecisions.length > 0 && (
        <section className="mb-8" aria-labelledby="urgent-heading">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 id="urgent-heading" className="font-display text-lg font-semibold text-ink flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-coral inline-block animate-pulse" />
                {plainEnglish ? 'Actions Needing Follow-up Today' : 'Decisions Requiring Immediate Check-in'}
              </h2>
              <p className="text-xs text-muted mt-0.5">
                {plainEnglish
                  ? 'Decisions your team scheduled that are now ready to verify real-world results.'
                  : 'Committed interventions whose scheduled evaluation deadline has arrived.'}
              </p>
            </div>
            <Link to="/follow-ups" className="text-xs text-teal hover:underline font-medium inline-flex items-center gap-1">
              <span>View all follow-ups ({dueAttention})</span>
              <ArrowRight size={13} />
            </Link>
          </div>

          <div className="grid md:grid-cols-2 gap-3">
            {urgentDecisions.map((dec) => (
              <div key={dec.id} className="decision-card decision-card-urgent flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <Badge variant="urgent" size="xs">
                      Check-in Due
                    </Badge>
                    <span className="text-xs font-mono text-muted truncate max-w-[150px]">
                      {dec.entity_id || 'Case'}
                    </span>
                  </div>
                  <h3 className="font-semibold text-ink text-sm">
                    {dec.action_name || dec.strategy || 'Committed Business Action'}
                  </h3>
                  <p className="text-xs text-muted mt-1 line-clamp-2">
                    {dec.notes || 'Time to record what happened.'}
                  </p>
                </div>
                <div className="mt-4 pt-3 border-t border-mist/60 flex items-center justify-between text-xs">
                  <span className="text-muted">
                    Assignee: <span className="text-ink font-medium">{dec.assignee?.name || 'Unassigned'}</span>
                  </span>
                  <Link
                    to={`/projects/${dec.project_id}?from=priorities#decision-${dec.id}`}
                    className="text-teal hover:underline font-semibold inline-flex items-center gap-1"
                  >
                    <span>Complete Check-in</span>
                    <ArrowRight size={12} />
                  </Link>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Active Business Objectives / Projects Portfolio */}
      <section className="mb-10" aria-labelledby="portfolio-heading">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 id="portfolio-heading" className="font-display text-lg font-semibold text-ink">
              Business Objectives & Model Readiness
            </h2>
            <p className="text-xs text-muted mt-0.5">
              High-stakes operational prediction workflows currently configured in your workspace.
            </p>
          </div>
          <Link to="/projects" className="text-xs text-teal hover:underline font-medium inline-flex items-center gap-1">
            <span>Manage all projects</span>
            <ArrowRight size={13} />
          </Link>
        </div>

        {loading ? (
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
        ) : projects.length === 0 ? (
          <EmptyState
            icon={Target}
            title="No business objectives configured yet"
            description="Connect a business dataset and define the target decision outcome (e.g. churn prevention, customer renewal, or demand forecasting)."
            actionLabel="Create Project"
            actionHref="/projects"
            secondaryLabel="Upload Dataset"
            secondaryHref="/datasets"
          />
        ) : (
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
            {projects.map((p) => {
              const isReady = p.status === 'ready' || p.status === 'trained'
              return (
                <div key={p.id} className="decision-card flex flex-col justify-between">
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-2">
                      <Badge variant={isReady ? 'safe' : 'caution'} size="xs">
                        {isReady ? 'Model Ready' : 'Setup Required'}
                      </Badge>
                      <span className="text-[11px] font-mono uppercase text-muted tracking-wide">
                        {p.problem_type === 'regression' ? 'Metric Estimate' : 'Classification'}
                      </span>
                    </div>

                    <Link to={`/projects/${p.id}`} className="block group">
                      <h3 className="font-display font-semibold text-base text-ink group-hover:text-teal transition-colors">
                        {p.name}
                      </h3>
                    </Link>
                    <p className="text-xs text-muted mt-1.5 line-clamp-2 leading-relaxed">
                      {p.description || p.target_description || `Targeting outcome: ${p.target_column || 'Not specified'}`}
                    </p>
                  </div>

                  <div className="mt-5 pt-3 border-t border-mist/60 flex items-center justify-between text-xs">
                    {isReady ? (
                      <div className="flex items-center gap-3">
                        <Link
                          to={`/customers?project=${p.id}`}
                          className="font-medium text-teal hover:underline inline-flex items-center gap-1"
                        >
                          <Briefcase size={12} />
                          <span>Customers</span>
                        </Link>
                        <span className="text-mist">·</span>
                        <Link
                          to={`/whatif/${p.id}`}
                          className="text-muted hover:text-ink"
                        >
                          Simulate Levers
                        </Link>
                      </div>
                    ) : (
                      <Link
                        to={`/projects/${p.id}`}
                        className="font-medium text-coral hover:underline inline-flex items-center gap-1"
                      >
                        <span>Complete Setup</span>
                        <ArrowRight size={12} />
                      </Link>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <section className="mb-6" aria-labelledby="how-heading">
        <h2 id="how-heading" className="font-display text-lg font-semibold text-ink mb-3">
          How it works
        </h2>
        <ol className="list-decimal pl-5 space-y-2 text-sm text-muted max-w-2xl">
          <li>
            <Link to="/projects" className="text-teal hover:underline">Train a model</Link> on past
            customers whose outcome you know.
          </li>
          <li>
            <Link to="/customers" className="text-teal hover:underline">Load today&apos;s customers</Link>{' '}
            to see who to contact. A few are held back at random.
          </li>
          <li>Contact the list, then record what happened to everyone.</li>
          <li>
            <Link to="/results" className="text-teal hover:underline">Compare the two groups</Link> to
            see whether contact helped.
          </li>
        </ol>
      </section>
    </div>
  )
}
