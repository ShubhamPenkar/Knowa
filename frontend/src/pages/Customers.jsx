import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, Upload } from 'lucide-react'
import ProjectPicker from '../components/common/ProjectPicker'
import ActionCosts from '../components/common/ActionCosts'
import ChooseColumn, { NAME_HINT } from '../components/common/ChooseColumn'
import Badge from '../components/ui/Badge'
import EmptyState from '../components/ui/EmptyState'
import { useToast } from '../components/ui/Toast'
import { GroupMessage } from '../components/common/AiHelp'
import { ConnectSheet } from '../components/common/Routine'
import { useAuth } from '../context/AuthContext'
import { TABLE_FILES, callThem, day, idBeside, money, percent, useApi, useLoad, useReadyProject, withoutExtension } from '../lib/api'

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
  const unsure = story.data?.useful === false
  const showUpload = !unsure && !story.loading && (uploading || (lists.data && runs.length === 0))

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
            Sorted by what to say, with the ones that matter most first.
          </p>
        </div>
        {runs.length > 0 && !unsure && (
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

      {unsure && lists.data && runs.length === 0 && (
        <EmptyState
          title="Knowa can't tell who to contact yet"
          description="Your file doesn't show it clearly enough, so there is no list. More customers, or more details about each one, may help."
          actionLabel="Add a fuller file"
          actionHref="/start"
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
        <List key={run.id} project={project} run={run} words={words} canWrite={user?.role !== 'viewer'} onChange={lists.reload} />
      )}

      {project && !uploading && !unsure && (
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

const ID_COLUMN = /(^|_|\s)id$|ID$/

/** Have Knowa read a file's columns. Nothing is saved yet. */
function checkFile(api, projectId, file) {
  const body = new FormData()
  body.append('file', file)
  return api(`/projects/${projectId}/lists/check-file`, { method: 'POST', body })
}

function guess(columns, pattern) {
  return columns.find((c) => pattern.test(c)) || ''
}

function FirstFile({ project, words, onDone }) {
  const api = useApi()
  const found = useLoad(`/projects/${project.id}/first-file`)
  const [idColumn, setIdColumn] = useState('')
  const [nameColumn, setNameColumn] = useState('')
  const [capacity, setCapacity] = useState('50')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const data = found.data
  useEffect(() => {
    if (data?.id_guess) setIdColumn(data.id_guess)
    if (data?.name_guess) setNameColumn(data.name_guess)
  }, [data?.id_guess, data?.name_guess])
  if (!data || !data.still_customers) return null

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onDone(
        await api(`/projects/${project.id}/lists/from-first-file`, {
          method: 'POST',
          body: { id_column: idColumn, name_column: nameColumn || null, capacity: capacity ? Number(capacity) : null },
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
          <ChooseColumn id="first-id" columns={data.columns} value={idColumn} onChange={setIdColumn} empty="Choose a column" />
        </Field>
        <Field id="first-name" label="Which column has their name?" hint={NAME_HINT}>
          <ChooseColumn id="first-name" columns={data.columns} value={nameColumn} onChange={setNameColumn} empty="None, show IDs" />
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
  const [found, setFound] = useState(null)
  const columns = found?.columns || []
  const [form, setForm] = useState({
    name: '',
    id_column: '',
    name_column: '',
    value_column: '',
    capacity: '',
    holdout: '10',
    outcome_window_days: '60',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const put = (key) => (value) => setForm((f) => ({ ...f, [key]: value }))
  const set = (key) => (e) => put(key)(e.target.value)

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
    setFound(null)
    if (!chosen) return
    try {
      const read = await checkFile(api, project.id, chosen)
      setFound(read)
      setForm((f) => ({
        ...f,
        name: f.name || withoutExtension(chosen.name),
        id_column: guess(read.columns, ID_COLUMN) || read.id_guess || '',
        name_column: read.name_guess || '',
        value_column: guess(read.columns, /value|revenue|ltv/i),
      }))
    } catch (err) {
      setError(err.message)
    }
  }

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    const body = new FormData()
    body.append('file', file)
    body.append('name', form.name)
    body.append('id_column', form.id_column)
    if (form.name_column) body.append('name_column', form.name_column)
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
          label="Customer file (Excel or CSV)"
          hint={`People who are customers today, with the same columns as your first file. ${repeats ? '' : `If it says who ${words.past}, they're left out.`}`}
        >
          <input id="list-file" type="file" accept={TABLE_FILES} onChange={(e) => choose(e.target.files?.[0])} className="input" />
        </Field>
        {/gym members/i.test(project.name) && !file && (
          <button type="button" className="text-sm text-teal hover:underline" onClick={useSample}>
            Use the sample gym&apos;s current members
          </button>
        )}
        {file && !found && !error && <p role="status" className="text-sm text-muted">Reading {file.name}…</p>}
        {file && found && (
          <>
            <p className="text-sm text-ink">
              Using <strong>{file.name}</strong>
              {found.sheet && <>, sheet <strong>{found.sheet}</strong></>}: {found.rows.toLocaleString()} rows
            </p>
            <Field id="list-id" label="Which column identifies each customer?">
              <ChooseColumn id="list-id" columns={columns} value={form.id_column} onChange={put('id_column')} empty="Choose a column" />
            </Field>
            <Field id="list-names" label="Which column has their name?" hint={NAME_HINT}>
              <ChooseColumn id="list-names" columns={columns} value={form.name_column} onChange={put('name_column')} empty="None, show IDs" />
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
                <ChooseColumn id="list-value" columns={columns} value={form.value_column} onChange={put('value_column')} empty="None" />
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

/** People to contact, a group at a time. The full list is one click away. */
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

/** Everyone left to contact, grouped by the response that suits them. */
function NextUp({ project, run, words, canWrite, onChange }) {
  const api = useApi()
  const toast = useToast()
  const base = `/projects/${project.id}/lists/${run.id}`
  const [open, setOpen] = useState(null) // the group being worked on; null means the first
  const [assignee, setAssignee] = useState('')
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState(null) // what was just ticked off, so it can be undone
  const [version, setVersion] = useState(0)
  const { data: groups, error, reload } = useLoad(`${base}/groups`)
  const people = (useLoad('/auth/members').data?.members || []).filter((m) => m.is_active !== false)

  if (error) return <Problem>{error}</Problem>
  if (!groups) return <div className="skeleton h-64 w-full" aria-label="Loading" />

  const total = groups.reduce((n, g) => n + g.left, 0)
  const all = run.groups.treat.customers
  const started = Math.max(0, all - total)
  const helper = people.find((m) => m.id === assignee)
  const current = open === '' ? '' : groups.some((g) => g.key === open) ? open : groups[0]?.key

  const refresh = () => {
    setVersion((v) => v + 1)
    reload()
    onChange()
  }

  const tick = async (body, name) => {
    setBusy(true)
    try {
      const done = await api(`${base}/follow-ups`, {
        method: 'POST',
        body: { ...body, assignee_user_id: assignee || null },
      })
      setLast(done.created ? { ids: done.prediction_ids, name: done.created === 1 ? name : null, helper: helper?.name } : null)
      refresh()
    } catch (err) {
      toast.error(err.message)
    }
    setBusy(false)
  }

  const undo = async () => {
    setBusy(true)
    try {
      const r = await api(`${base}/follow-ups/undo`, { method: 'POST', body: { prediction_ids: last.ids } })
      if (r.kept) toast.info(`${r.kept} already had notes or a result, so they stay in Follow-ups.`)
      setLast(null)
    } catch (err) {
      toast.error(err.message)
    }
    refresh()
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
          {total === 0 ? 'Everyone has been contacted' : `${total.toLocaleString()} left to contact`}
        </h2>
        <p className="text-sm text-muted tabular-nums">{started.toLocaleString()} of {all.toLocaleString()} done</p>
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
          {last.name || `${last.ids.length.toLocaleString()} customers`}{' '}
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
          <div className="mt-5 mb-3 flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-muted">
              {groups.length > 1
                ? 'Grouped by what suits each person. Work through one group at a time.'
                : 'The same response suits everyone on this list.'}
            </p>
            {canWrite && people.length > 1 && (
              <label className="text-sm text-muted flex items-center gap-2">
                Who will do it?
                <select className="input w-auto py-1.5" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                  <option value="">Me</option>
                  {people.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              </label>
            )}
          </div>
          <div className="space-y-3">
            {groups.map((g) => (
              <Group
                key={g.key}
                group={g}
                project={project}
                run={run}
                words={words}
                canWrite={canWrite}
                helper={helper}
                busy={busy}
                version={version}
                expanded={g.key === current}
                onToggle={() => setOpen(g.key === current ? '' : g.key)}
                onTick={tick}
              />
            ))}
          </div>
        </>
      )}
    </section>
  )
}

const MOST_AT_ONCE = 500 // the server's limit

function Group({ group: g, project, run, words, canWrite, helper, busy, version, expanded, onToggle, onTick }) {
  const id = `group-${encodeURIComponent(g.key)}`
  const some = Math.min(g.left, MOST_AT_ONCE)
  return (
    <div className="border border-mist rounded-control">
      <h3>
        <button
          type="button"
          className="w-full p-4 sm:px-5 flex items-center gap-4 text-left"
          aria-expanded={expanded}
          aria-controls={id}
          onClick={onToggle}
        >
          <span className="flex-1 min-w-0">
            <span className="block font-semibold text-ink">{g.action_name}</span>
            {g.shared && <span className="block mt-0.5 text-sm text-ink">{g.shared}</span>}
            <span className="block mt-0.5 text-sm text-muted">
              {g.left === 1 ? '1 person' : `${g.left.toLocaleString()} people`} ·{' '}
              {g.together ? 'one message works for everyone' : 'talk to each one'}
            </span>
          </span>
          <ChevronDown size={18} className={`shrink-0 text-muted transition-transform ${expanded ? 'rotate-180' : ''}`} aria-hidden="true" />
        </button>
      </h3>
      {expanded && (
        <div id={id} className="px-4 sm:px-5 pb-5 border-t border-mist pt-4">
          {g.how && <p className="text-sm text-ink max-w-2xl">{g.how}</p>}
          <GroupMessage group={g} project={project} run={run} />
          {g.together && canWrite && g.left > 1 && (
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <button type="button" className="btn-primary" disabled={busy} onClick={() => onTick({ group: g.key })}>
                {busy
                  ? 'Saving…'
                  : helper
                    ? `Give ${some === g.left ? 'all' : 'the first'} ${some.toLocaleString()} to ${helper.name}`
                    : `I've contacted ${some === g.left ? 'all' : 'the first'} ${some.toLocaleString()}`}
              </button>
              <DownloadList project={project} run={run} group={g.key}>Download these {g.left.toLocaleString()}</DownloadList>
            </div>
          )}
          <People
            key={version}
            group={g}
            project={project}
            run={run}
            words={words}
            canWrite={canWrite}
            helper={helper}
            busy={busy}
            onTick={onTick}
          />
        </div>
      )}
    </div>
  )
}

function People({ group: g, project, run, words, canWrite, helper, busy, onTick }) {
  const [size, setSize] = useState(BATCH)
  const query = new URLSearchParams({ todo: 'true', group: g.key, limit: size })
  const { data, error } = useLoad(`/projects/${project.id}/lists/${run.id}/customers?${query}`)
  if (error) return <Problem>{error}</Problem>
  if (!data) return <div className="skeleton h-40 w-full mt-5" aria-label="Loading" />
  const more = Math.min(BATCH, data.total - data.customers.length, 200 - size)
  return (
    <>
      <ol className="mt-5 border-t border-mist divide-y divide-mist">
        {data.customers.map((c) => (
          <li key={c.prediction_id} className="py-3 flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-6">
            <div className="flex-1 min-w-0">
              <p>
                <Link
                  to={`/customers/${c.prediction_id}?project=${project.id}`}
                  className="font-semibold text-ink underline decoration-mist underline-offset-4 hover:text-teal break-words"
                >
                  {callThem(c)}
                </Link>
                <span className="ml-3 text-sm text-muted">
                  {idBeside(c) && `${idBeside(c)} · `}
                  {percent(c.probability)} chance they {words.present}
                </span>
              </p>
              {c.signs.length > 0 && <p className="mt-1 text-sm text-muted">{c.signs.join(' · ')}</p>}
            </div>
            {canWrite && (
              <button
                type="button"
                className="btn-secondary shrink-0 self-start sm:self-auto"
                disabled={busy}
                onClick={() => onTick({ prediction_ids: [c.prediction_id] }, callThem(c))}
              >
                {helper ? `Give to ${helper.name}` : 'Contacted'}
              </button>
            )}
          </li>
        ))}
      </ol>
      {more > 0 && (
        <button type="button" className="btn-ghost mt-2" onClick={() => setSize((n) => n + more)}>
          Show {more} more
        </button>
      )}
    </>
  )
}

function DownloadList({ project, run, group, children }) {
  const { token } = useAuth()
  const toast = useToast()
  const download = async () => {
    const query = group ? `?group=${encodeURIComponent(group)}` : ''
    const res = await fetch(`/api/projects/${project.id}/lists/${run.id}/download${query}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      toast.error("Couldn't download the list. Please try again.")
      return
    }
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = group ? `${group.replace(/[^a-z0-9]+/gi, '-').toLowerCase()}.csv` : 'who-to-contact.csv'
    a.click()
    URL.revokeObjectURL(url)
  }
  return <button type="button" className="btn-secondary" onClick={download}>{children}</button>
}

/** Everything that explains a list, out of the way until someone wants it. */
function About({ project, run, words, canWrite, onChange }) {
  const toast = useToast()
  const [recording, setRecording] = useState(false)
  const base = `/projects/${project.id}/lists/${run.id}`
  const { treat, holdout } = run.groups
  const known = treat.outcomes + holdout.outcomes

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
          <DownloadList project={project} run={run}>Download to print or share</DownloadList>
          {canWrite && (
            <button type="button" className="btn-secondary" onClick={() => setRecording((v) => !v)}>
              {recording ? 'Close' : 'Record results from a file'}
            </button>
          )}
        </div>
        {recording && (
          <RecordOutcomes
            base={base}
            project={project}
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
          <input id="find-customer" type="search" className="input" placeholder="Name or customer ID" value={typed} onChange={(e) => setTyped(e.target.value)} />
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
                      {callThem(c)}
                    </Link>
                    {idBeside(c) && <span className="ml-2 text-xs text-muted">{idBeside(c)}</span>}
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

function RecordOutcomes({ base, project, onDone }) {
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
    try {
      const read = await checkFile(api, project.id, chosen)
      const id = guess(read.columns, ID_COLUMN) || read.id_guess || ''
      setColumns(read.columns)
      setIdColumn(id)
      setOutcomeColumn(read.columns.length === 2 ? read.columns.find((c) => c !== id) || '' : '')
    } catch (err) {
      setFile(null)
      setError(err.message)
    }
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
        label="File with what happened (Excel or CSV)"
        hint="Two columns are enough: the customer's ID, and what happened. Include the customers you left alone."
      >
        <input id="outcome-file" type="file" accept={TABLE_FILES} className="input" onChange={choose} />
      </Field>
      {file && (
        <div className="grid sm:grid-cols-2 gap-4">
          <Field id="outcome-id" label="Customer ID column">
            <ChooseColumn id="outcome-id" columns={columns} value={idColumn} onChange={setIdColumn} empty="Choose a column" />
          </Field>
          <Field id="outcome-col" label="Which column says what happened?">
            <ChooseColumn id="outcome-col" columns={columns} value={outcomeColumn} onChange={setOutcomeColumn} empty="Choose a column" />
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
