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

const PAGE = 50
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
            Your current customers, with the ones most worth a call at the top.
          </p>
        </div>
        {runs.length > 0 && (
          <button type="button" className="btn-primary" onClick={() => setUploading((v) => !v)}>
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
        {runs.length > 0 && (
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
        <List key={run.id} project={project} run={run} words={words} onChange={lists.reload} />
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

function List({ project, run, words, onChange }) {
  const api = useApi()
  const toast = useToast()
  const base = `/projects/${project.id}/lists/${run.id}`
  const [arm, setArm] = useState('treat')
  const [offset, setOffset] = useState(0)
  const [chosen, setChosen] = useState([])
  const [assignee, setAssignee] = useState('')
  const [busy, setBusy] = useState(false)
  const [recording, setRecording] = useState(false)
  const page = useLoad(`${base}/customers?arm=${arm}&limit=${PAGE}&offset=${offset}`)
  const members = useLoad('/auth/members')
  const people = members.data?.members || []
  const nameOf = (id) => people.find((m) => m.id === id)?.name

  const customers = page.data?.customers || []
  const total = page.data?.total || 0
  const open = customers.filter((c) => c.arm === 'treat' && !c.follow_up && !c.actual_outcome)
  const hasValue = customers.some((c) => c.customer_value != null)
  const hasSigns = customers.some((c) => c.signs?.length)

  useEffect(() => setChosen([]), [arm, offset])

  const commit = async () => {
    setBusy(true)
    try {
      const done = await api(`${base}/follow-ups`, {
        method: 'POST',
        body: { prediction_ids: chosen, assignee_user_id: assignee || null },
      })
      toast.success(`Added ${done.created} to follow-ups`)
      setChosen([])
      page.reload()
      onChange()
    } catch (err) {
      toast.error(err.message)
    }
    setBusy(false)
  }

  const known = run.groups.treat.outcomes + run.groups.holdout.outcomes

  return (
    <>
      <p className="text-sm text-ink mb-1">
        We checked {run.n_scored.toLocaleString()} customers. Contact{' '}
        <strong>{run.groups.treat.customers}</strong> of them, starting at the top. {' '}
        {run.acted_on > 0 && `You've started on ${run.acted_on}.`}
      </p>
      <p className="text-sm text-muted mb-4">
        {known > 0
          ? `You've recorded what happened to ${known} of ${run.groups.treat.customers + run.groups.holdout.customers}.`
          : `After ${day(run.window_ends_at)}, come back and tell us who ${words.past}.`}{' '}
        <button type="button" className="text-teal hover:underline" onClick={() => setRecording((v) => !v)}>
          {recording ? 'Close' : 'Record what happened'}
        </button>
        {known > 0 && (
          <>
            {' · '}
            <Link to={`/results?project=${project.id}`} className="text-teal hover:underline">
              See whether it worked
            </Link>
          </>
        )}
      </p>
      {run.warnings.map((w) => (
        <p key={w} className="text-sm text-[#f5b838] mb-2">{w}</p>
      ))}
      {recording && (
        <RecordOutcomes
          base={base}
          onDone={(message) => {
            toast.success(message)
            setRecording(false)
            page.reload()
            onChange()
          }}
        />
      )}

      <div className="flex flex-wrap gap-2 my-4" role="group" aria-label="Show">
        {GROUPS.map((g) => (
          <button
            key={g.arm}
            type="button"
            aria-pressed={arm === g.arm}
            onClick={() => {
              setArm(g.arm)
              setOffset(0)
            }}
            className={`px-3 py-1.5 text-xs border rounded-control ${
              arm === g.arm ? 'border-teal bg-teal-soft/30 text-ink' : 'border-mist text-muted hover:text-ink'
            }`}
          >
            {g.label} ({run.groups[g.arm].customers})
          </button>
        ))}
      </div>

      {arm === 'holdout' && (
        <p className="text-sm text-muted mb-4 max-w-2xl">
          Please don&apos;t contact these customers for now. We picked them at random, so what happens to
          them shows what would have happened without your help.
        </p>
      )}

      {arm === 'treat' && open.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 mb-4">
          <button
            type="button"
            className="btn-secondary text-xs"
            onClick={() => setChosen(chosen.length ? [] : open.map((c) => c.prediction_id))}
          >
            {chosen.length ? 'Clear selection' : `Select all ${open.length} on this page`}
          </button>
          <label className="text-sm text-muted flex items-center gap-2">
            Assign to
            <select className="input py-1" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">Me</option>
              {people.filter((m) => m.is_active !== false).map((m) => (
                <option key={m.id} value={m.id}>{m.name}</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn-primary text-xs" disabled={!chosen.length || busy} onClick={commit}>
            {busy ? 'Adding…' : `Add ${chosen.length || ''} to follow-ups`}
          </button>
        </div>
      )}

      {page.error && <Problem>{page.error}</Problem>}
      {page.data && customers.length === 0 && (
        <p className="text-sm text-muted border border-mist px-5 py-8">
          {arm === 'treat'
            ? 'Nobody here is worth the cost of contacting. Check the action costs or the customer values.'
            : 'No customers in this group.'}
        </p>
      )}
      {customers.length > 0 && (
        <div className="overflow-x-auto border border-mist">
          <table className="data-table w-full text-sm">
            <thead>
              <tr>
                {arm === 'treat' && <th className="w-8"><span className="sr-only">Select</span></th>}
                <th className="text-left">Customer</th>
                <th className="text-right">Chance they {words.present}</th>
                {hasSigns && <th className="text-left">Warning signs</th>}
                {hasValue && <th className="text-right">Value</th>}
                {arm !== 'none' && <th className="text-left">{arm === 'treat' ? 'What to do' : 'Would have done'}</th>}
                {hasValue && <th className="text-right">Likely gain</th>}
                <th className="text-left">Status</th>
              </tr>
            </thead>
            <tbody>
              {customers.map((c) => (
                <tr key={c.prediction_id}>
                  {arm === 'treat' && (
                    <td>
                      {open.includes(c) && (
                        <input
                          type="checkbox"
                          aria-label={`Select ${c.entity_id}`}
                          checked={chosen.includes(c.prediction_id)}
                          onChange={(e) =>
                            setChosen((ids) =>
                              e.target.checked
                                ? [...ids, c.prediction_id]
                                : ids.filter((i) => i !== c.prediction_id)
                            )
                          }
                        />
                      )}
                    </td>
                  )}
                  <td>
                    <Link
                      to={`/customers/${c.prediction_id}?project=${project.id}`}
                      className="text-ink hover:text-teal underline decoration-mist"
                    >
                      {c.entity_id}
                    </Link>
                  </td>
                  <td className="text-right tabular-nums">
                    {percent(c.probability)}
                    {c.low_confidence && <span className="text-muted"> (unsure)</span>}
                  </td>
                  {hasSigns && <td className="text-muted">{(c.signs || []).join(' · ')}</td>}
                  {hasValue && <td className="text-right tabular-nums">{money(c.customer_value)}</td>}
                  {arm !== 'none' && <td>{c.action_name}</td>}
                  {hasValue && <td className="text-right tabular-nums">{money(c.expected_net_value)}</td>}
                  <td><Status customer={c} nameOf={nameOf} words={words} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > PAGE && (
        <div className="mt-4 flex items-center gap-3 text-sm text-muted">
          <button type="button" className="btn-ghost text-xs" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            Previous
          </button>
          {offset + 1} to {Math.min(offset + PAGE, total)} of {total.toLocaleString()}
          <button type="button" className="btn-ghost text-xs" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
            Next
          </button>
        </div>
      )}
    </>
  )
}

function Status({ customer: c, nameOf, words }) {
  if (c.actual_outcome === 'positive') return <Badge variant="risk" size="xs">{sentence(words.past)}</Badge>
  if (c.actual_outcome === 'negative') return <Badge variant="safe" size="xs">Didn&apos;t {words.present.replace(/^are /, 'become ')}</Badge>
  if (c.follow_up) {
    const who = nameOf(c.follow_up.assignee_user_id)
    return <span className="text-teal">In follow-ups{who ? `, ${who}` : ''}</span>
  }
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
