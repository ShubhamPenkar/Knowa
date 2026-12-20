import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, TrendingUp, Users, ArrowRight, ShieldCheck, Gauge } from 'lucide-react'
import { useAuth } from '../../context/AuthContext'
import { ProgressBar } from '../ui/ProgressBar'
import { Badge } from '../ui/Badge'
import Spinner from './Spinner'

/**
 * Follow-ups by action, with workload. Says nothing about whether an action works.
 */
export default function PortfolioIntel({ projectId }) {
  const { token } = useAuth()
  const [intel, setIntel] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    ;(async () => {
      setLoading(true)
      setError('')
      try {
        const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
        const res = await fetch(`/api/projects/decisions/portfolio-intel${q}`, {
          headers: { Authorization: `Bearer ${token}` },
        })
        if (!res.ok) {
          if (!cancelled) {
            setIntel(null)
            setError('Could not load portfolio intelligence')
          }
          return
        }
        const data = await res.json()
        if (!cancelled) {
          setIntel(data)
          setError('')
        }
      } catch (err) {
        if (!cancelled) {
          setIntel(null)
          setError(err?.message || 'Could not load portfolio intelligence')
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [token, projectId])

  if (error && !intel) {
    return null
  }

  const actions = intel?.actions || []
  const alerts = intel?.capacity_alerts || []
  const counts = intel?.counts || {}

  return (
    <section className="mb-10 border border-mist" aria-label="Portfolio intelligence">
      <div className="px-5 py-4 border-b border-mist flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-display text-lg font-semibold text-ink">Follow-ups by action</h2>
          <p className="text-sm text-[var(--muted)] mt-1 max-w-2xl">
            {loading && !intel
              ? 'Loading…'
              : 'How much work is open for each action. Whether an action works is on the Results page.'}
          </p>
        </div>
        <Link to="/results" className="btn-ghost text-sm shrink-0">
          See results
        </Link>
      </div>

      {loading && !intel && (
        <div className="px-5 py-8 flex items-center gap-3 text-sm text-[var(--muted)]">
          <Spinner className="h-4 w-4" /> Reading ledger…
        </div>
      )}

      {intel && actions.length === 0 && (
        <div className="px-5 py-6 text-sm text-[var(--muted)]">
          No committed actions yet. Follow-ups you open from a customer list show up here.
        </div>
      )}

      {intel && actions.length > 0 && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-px bg-mist border-b border-mist">
            {[
              {
                label: 'Actions tracked',
                value: counts.actions ?? 0,
                accent: 'text-ink',
              },
              {
                label: 'Open follow-ups',
                value: counts.open ?? 0,
                accent: 'text-ink',
              },
              {
                label: 'Outcomes logged',
                value: counts.with_outcomes ?? 0,
                accent: 'text-teal',
              },
              {
                label: 'Over capacity',
                value: counts.over_capacity ?? 0,
                accent: (counts.over_capacity || 0) > 0 ? 'text-coral' : 'text-[var(--muted)]',
              },
            ].map((cell) => (
              <div key={cell.label} className="bg-paper px-4 py-4">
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

          {alerts.length > 0 && (
            <ul className="border-b border-mist divide-y divide-mist">
              {alerts.map((a) => (
                <li
                  key={a.action_code}
                  className="px-5 py-3 text-sm bg-coral-soft/30 text-ink"
                >
                  <span className="font-medium">Capacity — </span>
                  {a.plain}
                </li>
              ))}
            </ul>
          )}

          <ul className="divide-y divide-mist">
            {actions.slice(0, 8).map((a) => {
              const capRatio = a.capacity_open ? a.open_n / a.capacity_open : 0
              const capColor = capRatio >= 1 ? 'coral' : capRatio >= 0.75 ? 'amber' : 'teal'

              return (
                <li
                  key={a.action_code}
                  className="px-5 py-4 flex flex-wrap items-start justify-between gap-3 text-sm hover:bg-mist/15 transition-colors"
                >
                  <div className="min-w-0 max-w-xl">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-ink">{a.action_name}</span>
                      {a.over_capacity && (
                        <Badge variant="urgent" size="xs">
                          Over capacity
                        </Badge>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-5 text-xs text-[var(--muted)] tabular-nums shrink-0 items-center">
                    <div className="w-24">
                      <div className="flex justify-between items-baseline mb-1">
                        <span className="uppercase tracking-wide text-[10px]">Capacity</span>
                        <span className="text-ink text-xs font-semibold">
                          {a.open_n}/{a.capacity_open}
                        </span>
                      </div>
                      <ProgressBar
                        value={a.open_n}
                        max={a.capacity_open || 1}
                        color={capColor}
                        size="xs"
                      />
                    </div>
                    <div>
                      <div className="uppercase tracking-wide text-[10px]">Outcomes</div>
                      <div className="text-ink text-sm font-semibold mt-0.5">{a.outcome_n || 0}</div>
                    </div>
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      )}
    </section>
  )
}
