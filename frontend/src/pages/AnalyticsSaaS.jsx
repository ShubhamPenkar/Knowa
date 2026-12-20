import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  Download,
  RefreshCw,
  UserCheck,
  Clock,
  CheckCircle2,
  AlertTriangle,
  ArrowRight,
  Calendar,
  Sparkles,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../components/ui/Toast';
import { StackedBar } from '../components/ui/ProgressBar';
import { Badge } from '../components/ui/Badge';
import Spinner from '../components/common/Spinner';
import OrgHealthStrip from '../components/common/OrgHealthStrip';
import PortfolioIntel from '../components/common/PortfolioIntel';

function PortfolioStatSkeleton() {
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-px bg-mist border-b border-mist">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="bg-paper px-4 py-4">
          <div className="skeleton h-3 w-16 mb-3" />
          <div className="skeleton h-8 w-10" />
        </div>
      ))}
    </div>
  );
}

/**
 * Follow-ups across all projects.
 */
export default function AnalyticsSaaS() {
  const { token, user } = useAuth();
  const toast = useToast();
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedProject, setSelectedProject] = useState(null);
  const [portfolio, setPortfolio] = useState(null);
  const [portfolioLoading, setPortfolioLoading] = useState(false);
  const [portfolioError, setPortfolioError] = useState('');
  const [sweeping, setSweeping] = useState(false);
  const [sweepNote, setSweepNote] = useState('');
  const [mineOnly, setMineOnly] = useState(false);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (token) {
      fetchProjects();
    }
  }, [token]);

  useEffect(() => {
    if (token) {
      fetchPortfolio();
    }
  }, [token, mineOnly]);

  const fetchPortfolio = async () => {
    setPortfolioLoading(true);
    setPortfolioError('');
    try {
      const q = new URLSearchParams({ limit: '80' });
      if (mineOnly) q.set('mine', 'true');
      const res = await fetch(`/api/projects/decisions/portfolio?${q}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        setPortfolio(await res.json());
      } else {
        setPortfolio(null);
        const data = await res.json().catch(() => ({}));
        const detail = data.detail;
        setPortfolioError(
          typeof detail === 'string'
            ? detail
            : Array.isArray(detail)
              ? detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
              : `Could not load follow-ups (${res.status})`
        );
      }
    } catch (err) {
      console.error(err);
      setPortfolio(null);
      setPortfolioError(err?.message || 'Could not load follow-ups');
    }
    setPortfolioLoading(false);
  };

  const exportDecisions = async (fmt) => {
    setExporting(true);
    try {
      const q = new URLSearchParams({ format: fmt, include_activity: 'true', limit: '500' });
      if (mineOnly && user?.id) q.set('assignee_user_id', user.id);
      const res = await fetch(`/api/projects/decisions/export?${q}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const msg = typeof data.detail === 'string' ? data.detail : 'Could not export decisions';
        setSweepNote(msg);
        toast.error(msg);
        return;
      }
      if (fmt === 'csv') {
        const text = await res.text();
        const blob = new Blob([text], { type: 'text/csv' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'knowa-decisions.csv';
        a.click();
        URL.revokeObjectURL(url);
      } else {
        const data = await res.json();
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'knowa-decisions.json';
        a.click();
        URL.revokeObjectURL(url);
      }
      const note = `Exported decisions as ${fmt.toUpperCase()}.`;
      setSweepNote(note);
      toast.success(note);
    } catch (err) {
      const msg = err?.message || 'Could not export decisions';
      setSweepNote(msg);
      toast.error(msg);
    } finally {
      setExporting(false);
    }
  };

  const runRecheckSweep = async () => {
    setSweeping(true);
    setSweepNote('');
    try {
      const res = await fetch('/api/projects/decisions/recheck-sweep?limit=200', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg =
          typeof data.detail === 'string'
            ? data.detail
            : 'Could not mark overdue follow-ups';
        setSweepNote(msg);
        toast.error(msg);
      } else {
        const msg = data.plain_summary || `Flagged ${data.flagged || 0} follow-up(s).`;
        setSweepNote(msg);
        toast.success(msg);
        await fetchPortfolio();
      }
    } catch (err) {
      const msg = err?.message || 'Could not mark overdue follow-ups';
      setSweepNote(msg);
      toast.error(msg);
    }
    setSweeping(false);
  };

  const fetchProjects = async () => {
    try {
      const res = await fetch('/api/projects', {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setProjects(data);
        const trained = data.find((p) => p.status === 'trained' || p.status === 'ready');
        if (trained) {
          setSelectedProject(trained.id);
        }
      }
    } catch (err) {
      console.error(err);
    }
    setLoading(false);
  };

  const readyProjects = projects.filter((p) => p.status === 'trained' || p.status === 'ready');

  if (loading) {
    return (
      <div className="page flex justify-center items-center min-h-[40vh]">
        <Spinner />
      </div>
    );
  }

  const portfolioRows = portfolio
    ? [
        ...(portfolio.overdue || []).map((d) => ({ ...d, _bucket: 'Overdue' })),
        ...(portfolio.due_now || []).map((d) => ({ ...d, _bucket: 'Due now' })),
        ...(portfolio.upcoming || []).slice(0, 6).map((d) => ({
          ...d,
          _bucket: 'Upcoming',
        })),
      ]
    : [];

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <p className="page-kicker">Decision Accountability</p>
          <h1 className="page-title">Decision Ledger & Follow-up Board</h1>
          <p className="page-sub max-w-xl">
            What your team said it would do, who owns it, and when to check back.
          </p>
        </div>
        {readyProjects.length > 0 && selectedProject && (
          <div className="flex flex-wrap gap-2">
            <Link to={`/customers?project=${selectedProject}`} className="btn-primary">
              Customers
            </Link>
            <Link to={`/whatif/${selectedProject}`} className="btn-secondary">
              What-if
            </Link>
          </div>
        )}
      </div>

      <OrgHealthStrip projectId={selectedProject} variant="follow-ups" />

      <PortfolioIntel />

      {/* Org follow-up board — always first */}
      <section className="mb-10 border border-mist">
        <div className="px-5 py-4 border-b border-mist flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="font-display text-lg font-semibold text-ink">Follow-ups due</h2>
            <p className="text-sm text-[var(--muted)] mt-1 max-w-2xl">
              Across all projects — actions you saved from cases. Check in when they come due.
            </p>
          </div>
          <div className="flex flex-wrap gap-2 shrink-0 items-center">
            {user?.id && (
              <button
                type="button"
                onClick={() => setMineOnly((v) => !v)}
                className={`text-xs px-3 py-1.5 border rounded-control inline-flex items-center gap-1.5 ${
                  mineOnly
                    ? 'border-teal bg-teal-soft/30 text-ink'
                    : 'border-mist text-[var(--muted)] hover:text-ink'
                }`}
              >
                <UserCheck size={13} />
                <span>{mineOnly ? 'All follow-ups' : 'My follow-ups'}</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => exportDecisions('csv')}
              disabled={exporting || portfolioLoading}
              className="btn-ghost text-xs inline-flex items-center gap-1.5"
            >
              <Download size={13} />
              <span>{exporting ? 'Exporting…' : 'Export CSV'}</span>
            </button>
            <button
              type="button"
              onClick={() => exportDecisions('json')}
              disabled={exporting || portfolioLoading}
              className="btn-ghost text-xs inline-flex items-center gap-1.5"
            >
              <Download size={13} />
              <span>Export JSON</span>
            </button>
            <button
              type="button"
              onClick={runRecheckSweep}
              disabled={sweeping || portfolioLoading}
              className="btn-ghost text-xs inline-flex items-center gap-1.5"
              title="Mark due scheduled follow-ups ready for check-in"
            >
              <Clock size={13} />
              <span>{sweeping ? 'Updating…' : 'Mark overdue'}</span>
            </button>
            <button
              type="button"
              onClick={fetchPortfolio}
              disabled={portfolioLoading}
              className="btn-ghost text-xs inline-flex items-center gap-1.5"
            >
              <RefreshCw size={13} className={portfolioLoading ? 'animate-spin' : ''} />
              <span>{portfolioLoading ? 'Refreshing…' : 'Refresh'}</span>
            </button>
          </div>
        </div>
        {sweepNote && (
          <div className="px-5 py-2 border-b border-mist text-xs text-[var(--muted)]">
            {sweepNote}
          </div>
        )}
        {portfolioError && !portfolioLoading && (
          <div className="px-5 py-4 text-sm text-coral">{portfolioError}</div>
        )}
        {portfolioLoading && !portfolio && <PortfolioStatSkeleton />}
        {portfolio && (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-px bg-mist border-b border-mist">
              {[
                {
                  key: 'overdue',
                  label: 'Overdue',
                  value: portfolio.counts?.overdue ?? 0,
                  accent: 'text-coral',
                },
                {
                  key: 'due_now',
                  label: 'Due now',
                  value: portfolio.counts?.due_now ?? 0,
                  accent: 'text-ink',
                },
                {
                  key: 'upcoming',
                  label: 'Upcoming',
                  value: portfolio.counts?.upcoming ?? 0,
                  accent: 'text-teal',
                },
                {
                  key: 'closed_recent',
                  label: 'Closed recently',
                  value: portfolio.counts?.closed_recent ?? 0,
                  accent: 'text-[var(--muted)]',
                },
              ].map((cell) => (
                <div key={cell.key} className="bg-paper px-4 py-4">
                  <div className="text-[11px] uppercase tracking-wide text-[var(--muted)]">
                    {cell.label}
                  </div>
                  <div
                    className={`mt-1 font-display text-2xl font-semibold tabular-nums ${cell.accent}`}
                  >
                    {cell.value}
                  </div>
                </div>
              ))}
            </div>

            {/* Visual Portfolio Distribution Bar */}
            <div className="px-5 py-3.5 bg-surface/50 border-b border-mist">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-muted mb-2">
                Decision Pipeline Distribution
              </div>
              <StackedBar
                segments={[
                  { label: 'Overdue', value: portfolio.counts?.overdue ?? 0, colorClass: 'bg-coral' },
                  { label: 'Due now', value: portfolio.counts?.due_now ?? 0, colorClass: 'bg-[#f5b838]' },
                  { label: 'Upcoming', value: portfolio.counts?.upcoming ?? 0, colorClass: 'bg-teal' },
                  { label: 'Closed', value: portfolio.counts?.closed_recent ?? 0, colorClass: 'bg-mist' },
                ]}
              />
            </div>

            {portfolioRows.length === 0 ? (
              <div className="px-5 py-6 text-sm text-[var(--muted)]">
                No open follow-ups. Pick customers from your list and open a follow-up —
                it will show up here when a check-in is due.
              </div>
            ) : (
              <ul className="divide-y divide-mist">
                {portfolioRows.slice(0, 12).map((d) => (
                  <li
                    key={d.id}
                    className="px-5 py-3.5 flex flex-wrap items-start justify-between gap-3 text-sm hover:bg-mist/20 transition-colors"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-ink">{d.action_name}</span>
                        <Badge
                          variant={
                            d._bucket === 'Overdue'
                              ? 'urgent'
                              : d._bucket === 'Due now'
                                ? 'caution'
                                : 'safe'
                          }
                          size="xs"
                        >
                          {d._bucket}
                        </Badge>
                      </div>
                      <p className="text-xs text-[var(--muted)] mt-1">
                        {d.project_name ? `${d.project_name}` : ''}
                        {d.assignee?.name
                          ? ` · Owner: ${d.assignee.name}`
                          : ' · Unassigned'}
                        {d.recheck_date ? ` · Target: ${new Date(d.recheck_date).toLocaleDateString()}` : ''}
                      </p>
                    </div>
                    <Link
                      to={`/projects/${d.project_id}?from=ledger#decision-${d.id}`}
                      className="text-xs text-teal hover:underline font-semibold inline-flex items-center gap-1 shrink-0 mt-1"
                    >
                      <span>Inspect</span>
                      <ArrowRight size={12} />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {!portfolioLoading && !portfolio && !portfolioError && (
          <div className="px-5 py-6 text-sm text-[var(--muted)]">
            Follow-ups will appear here once you save actions from cases.
          </div>
        )}
      </section>
    </div>
  );
}
