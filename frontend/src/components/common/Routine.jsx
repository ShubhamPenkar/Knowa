import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { RefreshCw, Sheet } from 'lucide-react'
import ChooseColumn, { NAME_HINT } from './ChooseColumn'
import { callThem, day, money, useApi, useLoad } from '../../lib/api'

function Problem({ children }) {
  return <p role="alert" className="mt-3 text-sm text-coral">{children}</p>
}

const VERDICT_TEXT = {
  works: 'Contacting customers is working.',
  harms: 'Contacting customers seems to make things worse.',
  unclear: 'No clear effect yet. Any difference so far could be luck.',
  not_enough_data: 'Too early to tell.',
}

/**
 * This week at a glance. When the linked sheet is a week old, opening Home
 * refreshes it, so the routine runs even without a background scheduler.
 */
export function ThisWeek({ project, canWrite, onRefreshed }) {
  const api = useApi()
  const brief = useLoad(`/projects/${project.id}/briefing`)
  const [refreshing, setRefreshing] = useState(false)
  const [problem, setProblem] = useState('')
  const [allWorse, setAllWorse] = useState(false)
  const tried = useRef(false)
  const b = brief.data

  useEffect(() => {
    if (!b?.data?.stale || !canWrite || tried.current) return
    tried.current = true
    setRefreshing(true)
    api(`/projects/${project.id}/routine/sync`, { method: 'POST', body: { brief: true } })
      .then(() => {
        brief.reload()
        onRefreshed?.()
      })
      .catch((e) => setProblem(e.message))
      .finally(() => setRefreshing(false))
  }, [b, canWrite, api, project.id, brief, onRefreshed])

  if (!b || (!b.list && !b.data?.connected)) return null
  const { list, results: res, words } = b
  return (
    <section className="surface p-6 mb-10" aria-labelledby="week-heading">
      <p className="page-kicker">This week</p>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2 id="week-heading" className="font-display text-xl font-semibold text-ink">
          {!list
            ? 'Waiting for your first list'
            : list.left
              ? `${list.left.toLocaleString()} customers left to contact`
              : 'Everyone on your list has been contacted'}
        </h2>
        {list?.left > 0 && (
          <Link to={`/customers?project=${project.id}`} className="btn-primary">Start contacting</Link>
        )}
      </div>
      {refreshing && <p className="text-sm text-muted mt-1">Updating from your sheet…</p>}
      {problem && <Problem>{problem}</Problem>}

      <div className="mt-5 grid gap-6 md:grid-cols-3">
        <div>
          <h3 className="text-xs font-medium text-muted uppercase tracking-wide">What to do</h3>
          {list?.left ? (
            <ul className="mt-2 space-y-2 text-sm">
              {list.groups.slice(0, 3).map((g) => (
                <li key={g.key} className="text-ink">
                  {g.action_name}
                  <span className="block text-xs text-muted">{g.shared ? `${g.shared} · ` : ''}{g.left === 1 ? '1 person' : `${g.left.toLocaleString()} people`}</span>
                </li>
              ))}
              {list.groups.length > 3 && (
                <li className="text-xs text-muted">and {list.groups.length - 3} more</li>
              )}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-muted">Nobody left on this list.</p>
          )}
        </div>

        <div>
          <h3 className="text-xs font-medium text-muted uppercase tracking-wide">Follow-ups</h3>
          <p className="mt-2 text-sm text-ink">
            {b.overdue ? `${b.overdue} overdue` : 'Nothing overdue'}
            {b.due_this_week ? `, ${b.due_this_week} due this week` : ''}
          </p>
          <Link to="/follow-ups" className="mt-3 inline-block text-sm text-teal hover:underline">
            Open follow-ups
          </Link>
        </div>

        <div>
          <h3 className="text-xs font-medium text-muted uppercase tracking-wide">Did it work?</h3>
          <p className="mt-2 text-sm text-ink">{VERDICT_TEXT[res.verdict]}</p>
          {res.verdict === 'works' && res.kept != null && (
            <p className="mt-1 text-sm text-ink">
              About <strong>{Math.round(res.kept)}</strong> customers kept who would have {words.past}
              {res.value != null && (
                <>, worth about <strong>{money(res.value, res.currency)}</strong> a year</>
              )}
              .
            </p>
          )}
          {b.worked.map((a) => (
            <p key={a.action_name} className="mt-1 text-xs text-muted">
              {a.action_name}: {a.verdict === 'works' ? 'works' : 'makes things worse'}
            </p>
          ))}
          <Link to="/results" className="mt-3 inline-block text-sm text-teal hover:underline">
            See the results
          </Link>
        </div>
      </div>

      {b.worse?.total > 0 && (
        <div className="mt-6 pt-5 border-t border-mist">
          <h3 className="font-semibold text-ink">
            {b.worse.total.toLocaleString()} getting worse since {day(b.worse.since)}
          </h3>
          <ul className="mt-3 space-y-3 text-sm">
            {b.worse.customers.slice(0, allWorse ? undefined : 3).map((c) => (
              <li key={c.prediction_id} className="flex flex-wrap gap-x-4 gap-y-0.5">
                <Link to={`/customers/${c.prediction_id}?project=${project.id}`} className="text-ink underline decoration-mist hover:text-teal">
                  {callThem(c)}
                </Link>
                <span className="text-muted">
                  {c.changed.map((d) => `${d.label}: was ${d.before}, now ${d.now}`).join(' · ')}
                </span>
              </li>
            ))}
          </ul>
          {b.worse.customers.length > 3 && (
            <button type="button" className="mt-3 text-sm text-teal hover:underline" onClick={() => setAllWorse((v) => !v)}>
              {allWorse ? 'Show fewer' : `Show ${b.worse.customers.length - 3} more`}
            </button>
          )}
        </div>
      )}

      <p className="mt-6 pt-4 border-t border-mist text-xs text-muted">
        {b.data.connected ? (
          b.data.last_error ? (
            <span className="text-coral">Your sheet couldn&apos;t be read: {b.data.last_error}</span>
          ) : (
            <>Updated from your sheet{b.data.last_synced_at ? ` on ${day(b.data.last_synced_at)}` : ''}. Knowa refreshes it every week.</>
          )
        ) : (
          <>
            This list won&apos;t update by itself.{' '}
            <Link to="/customers#connect" className="text-teal hover:underline">Link your customer sheet</Link>{' '}
            and Knowa will refresh it every week.
          </>
        )}
      </p>
    </section>
  )
}

/** Link the sheet the owner already keeps, so lists and results update every week. */
export function ConnectSheet({ project, words, canWrite, onSynced }) {
  const api = useApi()
  const routine = useLoad(`/projects/${project.id}/routine`)
  const [open, setOpen] = useState(false)
  const [url, setUrl] = useState('')
  const [preview, setPreview] = useState(null)
  const [idColumn, setIdColumn] = useState('')
  const [nameColumn, setNameColumn] = useState('')
  const [valueColumn, setValueColumn] = useState('')
  const [capacity, setCapacity] = useState('50')
  const [email, setEmail] = useState(true)
  const [busy, setBusy] = useState('')
  const [problem, setProblem] = useState('')
  const [note, setNote] = useState('')
  const r = routine.data

  useEffect(() => {
    if (window.location.hash === '#connect') setOpen(true)
  }, [])

  if (!r) return null

  const run = async (label, work) => {
    setBusy(label)
    setProblem('')
    setNote('')
    try {
      await work()
    } catch (e) {
      setProblem(e.message)
    }
    setBusy('')
  }

  const check = () =>
    run('check', async () => {
      const p = await api(`/projects/${project.id}/routine/check-link`, {
        method: 'POST',
        body: { source_url: url },
      })
      setPreview(p)
      setIdColumn(p.id_guess || '')
      setNameColumn(p.name_guess || '')
    })

  const save = () =>
    run('save', async () => {
      await api(`/projects/${project.id}/routine`, {
        method: 'PUT',
        body: {
          source_url: url,
          id_column: idColumn,
          name_column: nameColumn,
          value_column: valueColumn || null,
          capacity: capacity ? Number(capacity) : null,
          weekly_email: email,
        },
      })
      setPreview(null)
      setUrl('')
      routine.reload()
    })

  const refresh = () =>
    run('sync', async () => {
      const result = await api(`/projects/${project.id}/routine/sync`, {
        method: 'POST',
        body: {},
      })
      setNote(
        `Read ${result.rows.toLocaleString()} rows. ${result.left} newly ${words.past}, ${result.stayed} confirmed staying.` +
          (result.new_list
            ? ` New list: ${result.new_list.to_contact} to contact.`
            : ' Your list is less than a week old, so Knowa kept it. A new one comes each week.'),
      )
      routine.reload()
      onSynced?.(result.new_list)
    })

  const disconnect = () =>
    run('off', async () => {
      await api(`/projects/${project.id}/routine`, { method: 'PUT', body: { source_url: '' } })
      routine.reload()
    })

  if (r.connected) {
    return (
      <section id="connect" className="surface p-4 mb-6 text-sm" aria-label="Linked customer sheet">
        <div className="flex flex-wrap items-center gap-3">
          <Sheet size={16} className="text-teal" aria-hidden="true" />
          <span className="text-ink">
            Linked to your sheet on {r.source}
            {r.last_synced_at ? `, last read ${day(r.last_synced_at)}` : ', not read yet'}
            {r.capacity ? `. Up to ${r.capacity} to contact each week` : ''}.
          </span>
          {canWrite && (
            <>
              <button type="button" className="btn-secondary" onClick={refresh} disabled={Boolean(busy)}>
                <RefreshCw size={14} className={busy === 'sync' ? 'animate-spin' : ''} aria-hidden="true" />
                {busy === 'sync' ? 'Reading your sheet…' : 'Refresh now'}
              </button>
              <button type="button" className="btn-ghost" onClick={disconnect} disabled={Boolean(busy)}>
                Unlink
              </button>
            </>
          )}
        </div>
        {r.last_error && <Problem>Last refresh failed: {r.last_error}</Problem>}
        {note && <p className="mt-3 text-muted">{note}</p>}
        {problem && <Problem>{problem}</Problem>}
      </section>
    )
  }

  if (!canWrite) return null
  if (!open) {
    return (
      <p className="mb-6 text-sm text-muted">
        Keep this list up to date without uploading files.{' '}
        <button type="button" className="text-teal hover:underline" onClick={() => setOpen(true)}>
          Link your customer sheet
        </button>
      </p>
    )
  }

  return (
    <section id="connect" className="surface p-6 mb-6" aria-labelledby="connect-heading">
      <h2 id="connect-heading" className="font-display text-lg font-semibold text-ink">
        Link your customer sheet
      </h2>
      <p className="text-sm text-muted mt-1 max-w-2xl">
        Paste the link to the Google Sheet (or online CSV or Excel file) where you keep your members. Every week Knowa
        reads it, notes who {words.past}, and makes a fresh list. In Google Sheets, set sharing to
        &quot;Anyone with the link can view&quot;. Knowa only reads it; it never changes your sheet.
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <label htmlFor="sheet-url" className="sr-only">Sheet link</label>
        <input
          id="sheet-url"
          className="input flex-1 min-w-[16rem]"
          placeholder="https://docs.google.com/spreadsheets/d/…"
          value={url}
          onChange={(e) => {
            setUrl(e.target.value)
            setPreview(null)
          }}
        />
        <button type="button" className="btn-secondary" onClick={check} disabled={!url || Boolean(busy)}>
          {busy === 'check' ? 'Checking…' : 'Check link'}
        </button>
      </div>

      {preview && (
        <div className="mt-5 space-y-4 max-w-xl">
          <p className="text-sm text-ink">
            Found {preview.rows.toLocaleString()} rows and {preview.columns.length} columns.
          </p>
          <div>
            <label htmlFor="sheet-id" className="block text-xs font-medium text-muted mb-1.5">
              Which column identifies each customer?
            </label>
            <select id="sheet-id" className="input" value={idColumn} onChange={(e) => setIdColumn(e.target.value)}>
              <option value="">Choose a column</option>
              {preview.columns.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="sheet-names" className="block text-xs font-medium text-muted mb-1.5">
              Which column has their name? (optional)
            </label>
            <ChooseColumn id="sheet-names" columns={preview.columns} value={nameColumn} onChange={setNameColumn} empty="None, show IDs" />
            <p className="mt-1 text-xs text-muted">{NAME_HINT}</p>
          </div>
          <div>
            <label htmlFor="sheet-value" className="block text-xs font-medium text-muted mb-1.5">
              Which column says what a customer pays? (optional)
            </label>
            <select id="sheet-value" className="input" value={valueColumn} onChange={(e) => setValueColumn(e.target.value)}>
              <option value="">None</option>
              {preview.columns.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="sheet-capacity" className="block text-xs font-medium text-muted mb-1.5">
              How many customers can you contact each week?
            </label>
            <input
              id="sheet-capacity"
              type="number"
              min="1"
              className="input w-32"
              value={capacity}
              onChange={(e) => setCapacity(e.target.value)}
            />
            <p className="mt-1 text-xs text-muted">Each week&apos;s list puts the ones most worth contacting first, up to this many.</p>
          </div>
          <label className="flex items-start gap-2 text-sm text-ink">
            <input type="checkbox" checked={email} onChange={(e) => setEmail(e.target.checked)} className="mt-1" />
            <span>
              Email owners and admins a short summary each week
              {!r.email_ready && (
                <span className="block text-xs text-muted">
                  Email isn&apos;t set up on this Knowa yet, so this starts once it is.
                </span>
              )}
            </span>
          </label>
          <button type="button" className="btn-primary" onClick={save} disabled={!idColumn || Boolean(busy)}>
            {busy === 'save' ? 'Saving…' : 'Link this sheet'}
          </button>
        </div>
      )}
      {problem && <Problem>{problem}</Problem>}
    </section>
  )
}

/** What one customer is worth, so results can be shown in money. */
export function CustomerWorth({ project, onSaved }) {
  const api = useApi()
  const routine = useLoad(`/projects/${project.id}/routine`)
  const [worth, setWorth] = useState('')
  const [currency, setCurrency] = useState('INR')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const r = routine.data

  useEffect(() => {
    if (!r) return
    if (r.customer_worth != null) setWorth(String(r.customer_worth))
    if (r.currency) setCurrency(r.currency)
  }, [r])

  if (!r) return null
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setProblem('')
    try {
      await api(`/projects/${project.id}/routine`, {
        method: 'PUT',
        body: { customer_worth: worth === '' ? null : Number(worth), currency },
      })
      routine.reload()
      onSaved?.()
    } catch (err) {
      setProblem(err.message)
    }
    setBusy(false)
  }

  return (
    <form onSubmit={save} className="mt-4 flex flex-wrap items-end gap-3 text-sm">
      <div>
        <label htmlFor="worth" className="block text-xs font-medium text-muted mb-1.5">
          What is one customer worth to you in a year?
        </label>
        <input
          id="worth"
          type="number"
          min="0"
          step="any"
          className="input w-40"
          value={worth}
          onChange={(e) => setWorth(e.target.value)}
        />
      </div>
      <div>
        <label htmlFor="currency" className="block text-xs font-medium text-muted mb-1.5">Currency</label>
        <select id="currency" className="input" value={currency} onChange={(e) => setCurrency(e.target.value)}>
          {r.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>
      <button type="submit" className="btn-secondary" disabled={busy || worth === ''}>
        {busy ? 'Saving…' : 'Show results in money'}
      </button>
      {problem && <Problem>{problem}</Problem>}
    </form>
  )
}
