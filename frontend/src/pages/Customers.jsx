import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Upload } from 'lucide-react'
import ProjectPicker from '../components/common/ProjectPicker'
import ActionCosts from '../components/common/ActionCosts'
import Badge from '../components/ui/Badge'
import EmptyState from '../components/ui/EmptyState'
import { useToast } from '../components/ui/Toast'
import { ConnectSheet } from '../components/common/Routine'
import { useAuth } from '../context/AuthContext'
import { csvColumns, day, money, percent, useApi, useLoad, useReadyProject } from '../lib/api'

const PAGE = 15
const GROUPS = [
  { arm: 'treat', label: 'To contact' },
  { arm: 'holdout', label: 'Leave alone, to compare' },
  { arm: 'none', label: 'Everyone else' },
]

/** Today's customers: upload a list, see who to contact first, record what happened. */
export default function Customers() {
  const { projects, project, pick, loading, error } = useReadyProject()
  const { user } = useAuth()
  const lists = useLoad(project ? `/projects/${project.id}/lists` : null)
  const story = useLoad(project ? `/projects/${project.id}/story` : null)
  const words = story.data?.words || { past: 'left', present: 'leave' }
  const [listId, setListId] = useState(null)
  const [uploading, setUploading] = useState(false)

  const runs = lists.data || []
  const run = runs.find((r) => r.id === listId) || runs[0] || null
  const showUpload = uploading || (lists.data && runs.length === 0)

  if (!loading && !project) {
    return (
      <div className="page">
        <h1 className="page-title mb-6">Who to contact</h1>
        {error ? (
          <Problem>{error}</Problem>
        ) : (
          <EmptyState
            title="Add your past customers first"
            description="We need to learn from what past customers did before we can say who to contact now."
            actionLabel="Get started"
            actionHref="/"
          />
        )}
      </div>
    )
  }

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">Who to contact</h1>
          <p className="page-sub max-w-xl">
            A few at a time, with the ones that matter most first.
          </p>
        </div>
        {runs.length > 0 && (
          <button type="button" className="btn-secondary" onClick={() => setUploading((v) => !v)}>
            {uploading ? 'Close' : 'New list'}
          </button>
        )}
      </div>

      <div className="mb-6 flex flex-wrap items-end gap-4">
        <ProjectPicker
          projects={projects}
          value={project?.id}
          onChange={(id) => {
            pick(id)
            setListId(null)
            setUploading(false)
          }}
          id="customers-project"
        />
        {runs.length > 1 && !uploading && (
          <div>
            <label htmlFor="customers-list" className="block text-xs font-medium text-muted mb-1.5">
              List
            </label>
            <select
              id="customers-list"
              className="input"
              value={run?.id || ''}
              onChange={(e) => setListId(e.target.value)}
            >
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({day(r.created_at)})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {lists.error && <Problem>{lists.error}</Problem>}

      {project && showUpload && (
        <UploadList
          repeats={story.data?.repeats}
          key={project.id}
          project={project}
          words={words}
          onDone={(created) => {
            setUploading(false)
            setListId(created.id)
            lists.reload()
          }}
        />
      )}

      {run && !uploading && (
        <List key={run.id} project={project} run={run} words={words} canWrite={user?.role !== 'viewer'} onChange={lists.reload} />
      )}

      {project && !uploading && (
        <ConnectSheet
          key={`sheet-${project.id}`}
          project={project}
          words={words}
          canWrite={user?.role !== 'viewer'}
          onSynced={(made) => {
            if (made) setListId(made.id)
            lists.reload()
          }}
        />
      )}
    </div>
  )
}

function Problem({ children }) {
  return (
    <p
      role="alert"
      className="mb-4 text-sm border border-coral/40 bg-coral-soft px-4 py-3 rounded-control"
    >
      {children}
    </p>
  )
}

function Field({ id, label, hint, children }) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-muted leading-relaxed">{hint}</p>}
    </div>
  )
}

const sentence = (text) => text[0].toUpperCase() + text.slice(1)

function guess(columns, pattern) {
  return columns.find((c) => pattern.test(c)) || ''
}

function FirstFile({ project, words, onDone }) {
  const api = useApi()
  const found = useLoad(`/projects/${project.id}/first-file`)
  const [idColumn, setIdColumn] = useState('')
  const [capacity, setCapacity] = useState('50')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const data = found.data
  useEffect(() => {
    if (data?.id_guess) setIdColumn(data.id_guess)
  }, [data?.id_guess])
  if (!data || !data.still_customers) return null

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onDone(
        await api(`/projects/${project.id}/lists/from-first-file`, {
          method: 'POST',
          body: { id_column: idColumn, capacity: capacity ? Number(capacity) : null },
        }),
      )
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="surface p-6 space-y-5 border border-teal/40">
      <div>
        <h2 className="font-display text-lg font-semibold text-ink">Use the file you set up with</h2>
        <p className="text-sm text-muted mt-1">
          It has {data.still_customers.toLocaleString()} customers{data.repeats ? `, including those who ${words.past} before` : ` who haven't ${words.past.replace(/^were /, 'been ')}`}.
          Knowa learned from these people too, so each one is scored by a version of Knowa that left them out.
          That keeps their scores as fair as anyone else&apos;s.
        </p>
      </div>
      <div className="grid sm:grid-cols-2 gap-4">
        <Field id="first-id" label="Which column identifies each customer?">
          <ColumnSelect id="first-id" columns={data.columns} value={idColumn} onChange={(e) => setIdColumn(e.target.value)} empty="Choose a column" />
        </Field>
        <Field id="first-capacity" label="How many can you contact?">
          <input id="first-capacity" type="number" min="1" className="input" value={capacity} onChange={(e) => setCapacity(e.target.value)} />
        </Field>
      </div>
      {error && <Problem>{error}</Problem>}
      <button type="submit" className="btn-primary" disabled={!idColumn || busy}>
        {busy ? 'Working it out…' : 'Show me who to contact'}
      </button>
    </form>
  )
}

function UploadList({ project, words, repeats, onDone }) {
  const api = useApi()
  const [file, setFile] = useState(null)
  const [columns, setColumns] = useState([])
  const [form, setForm] = useState({
    name: '',
    id_column: '',
    value_column: '',
    capacity: '',
    holdout: '10',
    outcome_window_days: '60',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))

  const useSample = async () => {
    const res = await fetch('/samples/current-members.csv')
    if (!res.ok) {
      setError("Couldn't load the sample data.")
      return
    }
    choose(new File([await res.blob()], 'Current members.csv', { type: 'text/csv' }))
  }

  const choose = async (chosen) => {
    setError('')
    setFile(chosen || null)
    if (!chosen) return
    const found = await csvColumns(chosen)
    setColumns(found)
    setForm((f) => ({
      ...f,
      name: f.name || chosen.name.replace(/\.csv$/i, ''),
      id_column: guess(found, /(^|_|\s)id$|ID$/),
      value_column: guess(found, /value|revenue|ltv/i),
    }))
  }

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    const body = new FormData()
    body.append('file', file)
    body.append('name', form.name)
    body.append('id_column', form.id_column)
    if (form.value_column) body.append('value_column', form.value_column)
    if (form.capacity) body.append('capacity', form.capacity)
    body.append('holdout_fraction', Number(form.holdout) / 100)
    body.append('outcome_window_days', form.outcome_window_days)
    try {
      onDone(await api(`/projects/${project.id}/lists`, { method: 'POST', body }))
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <div className="mb-8 max-w-2xl space-y-6">
      <FirstFile project={project} words={words} onDone={onDone} />
      <form onSubmit={submit} className="surface p-6 space-y-5">
        <h2 className="font-display text-lg font-semibold text-ink">Or upload a newer customer file</h2>
        <Field
          id="list-file"
          label="Customer file (CSV)"
          hint={`People who are customers today, with the same columns as your first file. ${repeats ? '' : `If it says who ${words.past}, they're left out.`}`}
        >
          <input id="list-file" type="file" accept=".csv" onChange={(e) => choose(e.target.files?.[0])} className="input" />
        </Field>
        {/gym members/i.test(project.name) && !file && (
          <button type="button" className="text-sm text-teal hover:underline" onClick={useSample}>
            Use the sample gym&apos;s current members
          </button>
        )}
        {file && (
          <>
            <p className="text-sm text-ink">Using <strong>{file.name}</strong></p>
            <Field id="list-id" label="Which column identifies each customer?">
              <ColumnSelect id="list-id" columns={columns} value={form.id_column} onChange={set('id_column')} empty="Choose a column" />
            </Field>
            <Field
              id="list-capacity"
              label="How many can you contact?"
              hint="Leave empty to include everyone worth contacting."
            >
              <input id="list-capacity" type="number" min="1" className="input" value={form.capacity} onChange={set('capacity')} />
            </Field>
            <details className="text-sm">
              <summary className="cursor-pointer text-ink font-medium">More options</summary>
              <div className="mt-4 space-y-4">
            <Field id="list-name" label="Name of this list">
              <input id="list-name" className="input" value={form.name} onChange={set('name')} />
            </Field>
            <div className="grid sm:grid-cols-2 gap-4">
              <Field
                id="list-value"
                label="What is each customer worth?"
                hint="A column such as yearly spend, not monthly. Puts valuable customers higher."
              >
                <ColumnSelect id="list-value" columns={columns} value={form.value_column} onChange={set('value_column')} empty="None" />
              </Field>
              <Field id="list-window" label="When should we check what happened?">
                <select id="list-window" className="input" value={form.outcome_window_days} onChange={set('outcome_window_days')}>
                  {[30, 60, 90].map((d) => (
                    <option key={d} value={d}>After {d} days</option>
                  ))}
                </select>
              </Field>
            </div>
            <Field
              id="list-holdout"
              label="How many should we leave alone, to compare?"
              hint="Picked at random. If the people you contact do better than these, you know contacting them helped."
            >
              <select id="list-holdout" className="input" value={form.holdout} onChange={set('holdout')}>
                <option value="10">10% (recommended to start)</option>
                <option value="20">20% (answers sooner)</option>
                <option value="50">50% (answers soonest)</option>
                <option value="0">None (you won&apos;t know if it worked)</option>
              </select>
            </Field>
              </div>
            </details>
          </>
        )}
        {error && <Problem>{error}</Problem>}
        <button type="submit" className="btn-primary inline-flex items-center gap-2" disabled={!file || !form.id_column || busy}>
          <Upload size={15} /> {busy ? 'Working it out…' : 'Show me who to contact'}
        </button>
      </form>
      <details className="text-sm">
        <summary className="cursor-pointer text-ink font-medium">What does each action cost you?</summary>
        <div className="mt-4"><ActionCosts projectId={project.id} /></div>
      </details>
    </div>
  )
}

function ColumnSelect({ id, columns, value, onChange, empty }) {
  return (
    <select id={id} className="input" value={value} onChange={onChange}>
      <option value="">{empty}</option>
      {columns.map((c) => (
        <option key={c} value={c}>{c}</option>
      ))}
    </select>
  )
}

/** The next few people, ticked off a handful at a time. The full list is one click away. */
function List({ project, run, words, canWrite, onChange }) {
  const [full, setFull] = useState(false)
  const [version, setVersion] = useState(0) // changes when the full list should reload
  return (
    <>
      <NextUp
        key={`next-${version}`}
        project={project}
        run={run}
        words={words}
        canWrite={canWrite}
        onChange={onChange}
      />
      <div className="mt-10 border-t border-mist divide-y divide-mist">
        <About
          project={project}
          run={run}
          words={words}
          canWrite={canWrite}
          onChange={() => {
            setVersion((v) => v + 1)
            onChange()
          }}
        />
        <details open={full} onToggle={(e) => setFull(e.currentTarget.open)}>
          <summary className="py-4 cursor-pointer font-medium text-ink">
            Look someone up, or see all {run.n_scored.toLocaleString()} customers
          </summary>
          {full && <FullList project={project} run={run} words={words} />}
        </details>
      </div>
    </>
  )
}

const BATCH = 5

function NextUp({ project, run, words, canWrite, onChange }) {
  const api = useApi()
  const toast = useToast()
  const base = `/projects/${project.id}/lists/${run.id}`
  const [size, setSize] = useState(BATCH)
  const [assignee, setAssignee] = useState('')
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState(null) // what was just ticked off, so it can be undone
  const page = useLoad(`${base}/customers?todo=true&limit=${size}`)
  const people = (useLoad('/auth/members').data?.members || []).filter((m) => m.is_active !== false)

  if (page.error) return <Problem>{page.error}</Problem>
  if (!page.data) return <div className="skeleton h-64 w-full" aria-label="Loading" />

  const { customers, total } = page.data
  const all = run.groups.treat.customers
  const started = Math.max(0, all - total)
  const helper = people.find((m) => m.id === assignee)
  const sameAction = customers.length > 1 && customers.every((c) => c.action_code === customers[0].action_code)

  const tick = async (chosen) => {
    setBusy(true)
    try {
      await api(`${base}/follow-ups`, {
        method: 'POST',
        body: { prediction_ids: chosen.map((c) => c.prediction_id), assignee_user_id: assignee || null },
      })
      setLast({ chosen, helper: helper?.name })
      setSize(BATCH)
      page.reload()
      onChange()
    } catch (err) {
      toast.error(err.message)
    }
    setBusy(false)
  }

  const undo = async () => {
    setBusy(true)
    try {
      for (const c of last.chosen) {
        const { follow_up: f } = await api(`/projects/${project.id}/customers/${c.prediction_id}`)
        if (f?.open) await api(`/projects/${project.id}/decisions/${f.id}/undo`, { method: 'POST' })
      }
      setLast(null)
    } catch (err) {
      toast.error(err.message)
    }
    page.reload()
    onChange()
    setBusy(false)
  }

  if (all === 0) {
    return (
      <p className="text-sm text-ink border border-mist rounded-control px-5 py-6">
        Nobody on this list is worth the cost of contacting. Look under “About this list” for why, then
        check the action costs or the customer values.
      </p>
    )
  }

  return (
    <section aria-labelledby="next-up">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="next-up" className="font-display text-xl font-semibold text-ink">
          {total === 0 ? 'Everyone has been contacted' : total === 1 ? 'One left to contact' : customers.length < total ? `Next ${customers.length} to contact` : `Last ${total} to contact`}
        </h2>
        <p className="text-sm text-muted tabular-nums">{started} of {all} done</p>
      </div>
      <div
        className="mt-3 h-1.5 bg-mist rounded-sm overflow-hidden"
        role="progressbar"
        aria-label="Customers contacted"
        aria-valuemin={0}
        aria-valuemax={all}
        aria-valuenow={started}
      >
        <div className="h-full bg-teal transition-all" style={{ width: `${(started / all) * 100}%` }} />
      </div>

      {last && (
        <p role="status" className="mt-4 text-sm text-ink">
          {last.chosen.length === 1 ? last.chosen[0].entity_id : `${last.chosen.length} customers`}{' '}
          {last.helper ? `given to ${last.helper}` : 'marked as contacted'} and moved to{' '}
          <Link to="/follow-ups" className="text-teal hover:underline">Follow-ups</Link>.{' '}
          <button type="button" className="text-teal hover:underline" disabled={busy} onClick={undo}>Undo</button>
        </p>
      )}

      {total === 0 ? (
        <p className="mt-5 text-sm text-muted">
          After {day(run.window_ends_at)}, record who {words.past} in{' '}
          <Link to="/follow-ups" className="text-teal hover:underline">Follow-ups</Link>.
        </p>
      ) : (
        <>
          {sameAction && (
            <p className="mt-5 text-sm text-ink max-w-2xl">
              <strong>{customers[0].action_name}.</strong>{' '}
              <span className="text-muted">{customers[0].action_description}</span>
            </p>
          )}
          <ol className="mt-4 border border-mist rounded-control divide-y divide-mist">
            {customers.map((c) => (
              <li key={c.prediction_id} className="p-4 sm:px-5 flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-6">
                <div className="flex-1 min-w-0">
                  <p>
                    <Link
                      to={`/customers/${c.prediction_id}?project=${project.id}`}
                      className="font-semibold text-ink underline decoration-mist underline-offset-4 hover:text-teal break-words"
                    >
                      {c.entity_id}
                    </Link>
                    <span className="ml-3 text-sm text-muted">
                      {percent(c.probability)} chance they {words.present}
                    </span>
                  </p>
                  {c.signs.length > 0 && <p className="mt-1 text-sm text-muted">{c.signs.join(' · ')}</p>}
                  {!sameAction && <p className="mt-1 text-sm text-ink">{c.action_name}</p>}
                </div>
                {canWrite && (
                  <button type="button" className="btn-secondary shrink-0 self-start sm:self-auto" disabled={busy} onClick={() => tick([c])}>
                    {helper ? `Give to ${helper.name}` : 'Contacted'}
                  </button>
                )}
              </li>
            ))}
          </ol>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            {canWrite && customers.length > 1 && (
              <button type="button" className="btn-primary" disabled={busy} onClick={() => tick(customers)}>
                {busy ? 'Saving…' : helper ? `Give these ${customers.length} to ${helper.name}` : `Mark all ${customers.length} as contacted`}
              </button>
            )}
            {customers.length < total && (
              <button type="button" className="btn-ghost" onClick={() => setSize((n) => n + BATCH)}>
                Show {Math.min(BATCH, total - customers.length)} more
              </button>
            )}
            {canWrite && people.length > 1 && (
              <label className="text-sm text-muted flex items-center gap-2 sm:ml-auto">
                Who will do it?
                <select className="input w-auto py-1.5" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                  <option value="">Me</option>
                  {people.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              </label>
            )}
          </div>
        </>
      )}
    </section>
  )
}

/** Everything that explains a list, out of the way until someone wants it. */
function About({ project, run, words, canWrite, onChange }) {
  const { token } = useAuth()
  const toast = useToast()
  const [recording, setRecording] = useState(false)
  const base = `/projects/${project.id}/lists/${run.id}`
  const { treat, holdout } = run.groups
  const known = treat.outcomes + holdout.outcomes

  const download = async () => {
    const res = await fetch(`/api${base}/download`, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) {
      toast.error("Couldn't download the list. Please try again.")
      return
    }
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = 'who-to-contact.csv'
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <details open={treat.customers === 0 || undefined}>
      <summary className="py-4 cursor-pointer font-medium text-ink">About this list</summary>
      <div className="pb-6 space-y-3 text-sm text-muted max-w-2xl">
        <p>
          We checked {run.n_scored.toLocaleString()} customers and chose {treat.customers.toLocaleString()} to
          contact, the ones where it should help most first.
        </p>
        {holdout.customers > 0 && (
          <p>
            We also picked {holdout.customers.toLocaleString()} at random to leave alone. Comparing the two groups
            is how you find out whether contacting people helps.
          </p>
        )}
        {run.warnings.map((w) => <p key={w}>{w}</p>)}
        <p>
          {known > 0
            ? `You've recorded what happened to ${known.toLocaleString()} of ${(treat.customers + holdout.customers).toLocaleString()}.`
            : `After ${day(run.window_ends_at)}, record who ${words.past}, including the ones you left alone.`}
          {known > 0 && (
            <>
              {' '}
              <Link to={`/results?project=${project.id}`} className="text-teal hover:underline">See whether it worked</Link>
            </>
          )}
        </p>
        <div className="flex flex-wrap gap-3 pt-1">
          <button type="button" className="btn-secondary" onClick={download}>Download to print or share</button>
          {canWrite && (
            <button type="button" className="btn-secondary" onClick={() => setRecording((v) => !v)}>
              {recording ? 'Close' : 'Record results from a file'}
            </button>
          )}
        </div>
        {recording && (
          <RecordOutcomes
            base={base}
            onDone={(message) => {
              toast.success(message)
              setRecording(false)
              onChange()
            }}
          />
        )}
      </div>
    </details>
  )
}

function FullList({ project, run, words }) {
  const base = `/projects/${project.id}/lists/${run.id}`
  const [arm, setArm] = useState('')
  const [offset, setOffset] = useState(0)
  const [typed, setTyped] = useState('')
  const [search, setSearch] = useState('')
  useEffect(() => {
    const t = setTimeout(() => {
      setSearch(typed.trim())
      setOffset(0)
    }, 300)
    return () => clearTimeout(t)
  }, [typed])
  const query = new URLSearchParams({ limit: PAGE, offset })
  if (arm) query.set('arm', arm)
  if (search) query.set('search', search)
  const page = useLoad(`${base}/customers?${query}`)
  const people = useLoad('/auth/members').data?.members || []
  const nameOf = (id) => people.find((m) => m.id === id)?.name
  const customers = page.data?.customers || []
  const total = page.data?.total || 0
  const hasValue = customers.some((c) => c.customer_value != null)

  return (
    <div className="pb-6">
      <div className="flex flex-wrap gap-4 mb-4">
        <div className="w-full sm:w-64">
          <label htmlFor="find-customer" className="block text-sm text-muted mb-1">Find a customer</label>
          <input id="find-customer" type="search" className="input" placeholder="Customer ID" value={typed} onChange={(e) => setTyped(e.target.value)} />
        </div>
        <div className="w-full sm:w-64">
          <label htmlFor="which-group" className="block text-sm text-muted mb-1">Show</label>
          <select
            id="which-group"
            className="input"
            value={arm}
            onChange={(e) => {
              setArm(e.target.value)
              setOffset(0)
            }}
          >
            <option value="">Everyone</option>
            {GROUPS.map((g) => (
              <option key={g.arm} value={g.arm}>{g.label} ({run.groups[g.arm].customers.toLocaleString()})</option>
            ))}
          </select>
        </div>
      </div>
      {page.error && <Problem>{page.error}</Problem>}
      {page.data && customers.length === 0 && (
        <p className="text-sm text-muted">{search ? `No customer matches “${search}”.` : 'No customers in this group.'}</p>
      )}
      {customers.length > 0 && (
        <div className="overflow-x-auto border border-mist">
          <table className="data-table">
            <thead>
              <tr>
                <th>Customer</th>
                <th>Chance they {words.present}</th>
                {hasValue && <th>Worth</th>}
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {customers.map((c) => (
                <tr key={c.prediction_id}>
                  <td>
                    <Link to={`/customers/${c.prediction_id}?project=${project.id}`} className="underline decoration-mist hover:text-teal">
                      {c.entity_id}
                    </Link>
                  </td>
                  <td className="tabular-nums">{percent(c.probability)}</td>
                  {hasValue && <td className="tabular-nums">{money(c.customer_value)}</td>}
                  <td><Status customer={c} nameOf={nameOf} words={words} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > PAGE && (
        <div className="mt-4 flex items-center gap-3 text-sm text-muted">
          <button type="button" className="btn-ghost" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>Previous</button>
          {(offset + 1).toLocaleString()} to {Math.min(offset + PAGE, total).toLocaleString()} of {total.toLocaleString()}
          <button type="button" className="btn-ghost" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Next</button>
        </div>
      )}
    </div>
  )
}

function Status({ customer: c, nameOf, words }) {
  if (c.actual_outcome === 'positive') return <Badge variant="risk" size="xs">{sentence(words.past)}</Badge>
  if (c.actual_outcome === 'negative') return <Badge variant="safe" size="xs">Didn&apos;t {words.present.replace(/^are /, 'become ')}</Badge>
  if (c.follow_up) {
    const who = nameOf(c.follow_up.assignee_user_id)
    return <span className="text-teal">In follow-ups{who ? `, ${who}` : ''}</span>
  }
  if (c.arm === 'holdout') return <span className="text-muted">Leave alone, to compare</span>
  if (c.carried_over) return <span className="text-muted">Same group as an earlier list</span>
  return <span className="text-muted">{c.arm === 'treat' ? 'Not started' : ''}</span>
}

function RecordOutcomes({ base, onDone }) {
  const api = useApi()
  const [file, setFile] = useState(null)
  const [columns, setColumns] = useState([])
  const [idColumn, setIdColumn] = useState('')
  const [outcomeColumn, setOutcomeColumn] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const choose = async (e) => {
    const chosen = e.target.files?.[0]
    setFile(chosen || null)
    setError('')
    if (!chosen) return
    const found = await csvColumns(chosen)
    const id = guess(found, /(^|_|\s)id$|ID$/)
    setColumns(found)
    setIdColumn(id)
    setOutcomeColumn(found.length === 2 ? found.find((c) => c !== id) || '' : '')
  }

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    const body = new FormData()
    body.append('file', file)
    body.append('id_column', idColumn)
    body.append('outcome_column', outcomeColumn)
    try {
      const r = await api(`${base}/outcomes`, { method: 'POST', body })
      onDone(`Saved what happened to ${r.matched} customers`)
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="surface p-5 my-4 space-y-4 max-w-2xl">
      <Field
        id="outcome-file"
        label="File with what happened (CSV)"
        hint="Two columns are enough: the customer's ID, and what happened. Include the customers you left alone."
      >
        <input id="outcome-file" type="file" accept=".csv" className="input" onChange={choose} />
      </Field>
      {file && (
        <div className="grid sm:grid-cols-2 gap-4">
          <Field id="outcome-id" label="Customer ID column">
            <ColumnSelect id="outcome-id" columns={columns} value={idColumn} onChange={(e) => setIdColumn(e.target.value)} empty="Choose a column" />
          </Field>
          <Field id="outcome-col" label="Which column says what happened?">
            <ColumnSelect id="outcome-col" columns={columns} value={outcomeColumn} onChange={(e) => setOutcomeColumn(e.target.value)} empty="Choose a column" />
          </Field>
        </div>
      )}
      {error && <Problem>{error}</Problem>}
      <button type="submit" className="btn-primary" disabled={!idColumn || !outcomeColumn || busy}>
        {busy ? 'Saving…' : 'Save'}
      </button>
    </form>
  )
}
