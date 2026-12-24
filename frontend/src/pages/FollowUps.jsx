import { useState } from 'react'
import { Link } from 'react-router-dom'
import EmptyState from '../components/ui/EmptyState'
import { useToast } from '../components/ui/Toast'
import { useAuth } from '../context/AuthContext'
import { callThem, idBeside, day, useApi, useLoad } from '../lib/api'

const STEP = 10

/** People already contacted: record what happened when it's time, without opening each one. */
export default function FollowUps() {
  const { user } = useAuth()
  const [mine, setMine] = useState(false)
  const [tab, setTab] = useState(null)
  const [shown, setShown] = useState(STEP)
  const { data, loading, error, reload } = useLoad(
    `/projects/decisions/portfolio?limit=50${mine ? '&mine=true' : ''}`,
  )

  if (loading && !data) return <div className="page"><div className="skeleton h-64 w-full" aria-label="Loading" /></div>
  if (error) return <div className="page"><p role="alert" className="text-sm text-coral">{error}</p></div>

  const n = data.counts
  const tabs = [
    { id: 'now', label: 'Check now', count: n.overdue + n.due_now, rows: [...data.overdue, ...data.due_now] },
    { id: 'later', label: 'Later', count: n.upcoming, rows: data.upcoming },
    { id: 'done', label: 'Done recently', count: n.closed_recent, rows: data.closed_recent },
  ]
  const current = tabs.find((t) => t.id === tab) || tabs.find((t) => t.count > 0) || tabs[0]
  const rows = current.rows
  const several = new Set(tabs.flatMap((t) => t.rows.map((d) => d.project_id))).size > 1
  const none = tabs.every((t) => t.count === 0)

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">Follow-ups</h1>
          <p className="page-sub">Everyone you&apos;ve contacted. When it&apos;s time, tell us how it went.</p>
        </div>
        {!(none && !mine) && (
          <label className="flex items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />
            Only mine
          </label>
        )}
      </div>

      {none ? (
        <EmptyState
          title={mine ? 'Nothing assigned to you' : 'Nobody contacted yet'}
          description="Mark customers as contacted on the Who to contact page and they'll appear here."
          actionLabel="See who to contact"
          actionHref="/customers"
        />
      ) : (
        <>
          <div className="flex flex-wrap gap-2 mb-5" role="group" aria-label="Show">
            {tabs.map((t) => (
              <button
                key={t.id}
                type="button"
                aria-pressed={t.id === current.id}
                onClick={() => {
                  setTab(t.id)
                  setShown(STEP)
                }}
                className={`px-3.5 py-2 text-sm border rounded-control ${
                  t.id === current.id ? 'border-teal bg-teal-soft/30 text-ink' : 'border-mist text-muted hover:text-ink'
                }`}
              >
                {t.label} ({t.count.toLocaleString()})
              </button>
            ))}
          </div>
          {rows.length === 0 ? (
            <p className="text-sm text-muted">
              {current.id === 'now' ? 'Nothing to check today.' : 'Nothing here.'}
            </p>
          ) : (
            <ul className="border border-mist rounded-control divide-y divide-mist">
              {rows.slice(0, shown).map((d) => (
                <Row
                  key={d.id}
                  item={d}
                  tab={current.id}
                  showProject={several}
                  canWrite={user?.role !== 'viewer'}
                  onChange={() => {
                    setTab(current.id)
                    reload()
                  }}
                />
              ))}
            </ul>
          )}
          {rows.length > shown && (
            <button type="button" className="btn-ghost mt-3" onClick={() => setShown((s) => s + STEP)}>
              Show {Math.min(STEP, rows.length - shown)} more
            </button>
          )}
          {rows.length <= shown && current.count > rows.length && (
            <p className="mt-3 text-sm text-muted">
              Showing the first {rows.length} of {current.count.toLocaleString()}. The rest appear as you finish these.
            </p>
          )}
        </>
      )}
    </div>
  )
}

const outcomes = (words) => ({
  negative: `Didn't ${words.present.replace(/^are /, 'become ')}`,
  positive: words.past[0].toUpperCase() + words.past.slice(1),
})

function Row({ item: d, tab, showProject, canWrite, onChange }) {
  const api = useApi()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const said = d.words && outcomes(d.words)

  const send = async (path, body) => {
    setBusy(true)
    try {
      await api(`/projects/${d.project_id}/decisions/${d.id}/${path}`, { method: 'POST', body })
      onChange()
      return true
    } catch (err) {
      toast.error(err.message)
      return false
    } finally {
      setBusy(false)
    }
  }
  const record = async (outcome) => {
    const saved = await send('check-in', { actual_outcome: outcome, close: true, schedule_next: false })
    if (saved) toast.success(`${callThem(d)}: ${said[outcome].toLowerCase()}. You can undo this under Done recently.`)
  }

  const facts = [
    d.action_name,
    showProject && d.project_name,
    d.assignee?.name,
    tab !== 'done' && d.recheck_at && `${tab === 'now' ? 'Due' : 'Check back'} ${day(d.recheck_at)}`,
  ].filter(Boolean)

  return (
    <li className="p-4 sm:px-5 flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-6 text-sm">
      <div className="flex-1 min-w-0">
        <Link
          to={
            d.prediction_id
              ? `/customers/${d.prediction_id}?project=${d.project_id}&from=follow-ups`
              : `/projects/${d.project_id}?from=ledger#decision-${d.id}`
          }
          className="font-semibold text-ink underline decoration-mist underline-offset-4 hover:text-teal break-words"
        >
          {callThem(d)}
        </Link>
        {idBeside(d) && <span className="ml-2 text-xs text-muted">{idBeside(d)}</span>}
        <p className="mt-1 text-muted">{facts.join(' · ')}</p>
      </div>
      {tab === 'now' && canWrite && said && (
        <div className="flex flex-wrap gap-2 shrink-0">
          <button type="button" className="btn-secondary" disabled={busy} onClick={() => record('negative')}>{said.negative}</button>
          <button type="button" className="btn-secondary" disabled={busy} onClick={() => record('positive')}>{said.positive}</button>
        </div>
      )}
      {tab === 'done' && (
        <div className="flex items-center gap-3 shrink-0">
          <span className="text-ink">{said?.[d.actual_outcome] || 'Closed'}</span>
          {canWrite && said?.[d.actual_outcome] && (
            <button type="button" className="text-teal hover:underline" disabled={busy} onClick={() => send('undo')}>Undo</button>
          )}
        </div>
      )}
    </li>
  )
}
