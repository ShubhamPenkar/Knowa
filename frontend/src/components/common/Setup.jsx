import { useState } from 'react'
import { Upload } from 'lucide-react'
import { TABLE_FILES, useApi, useLoad, withoutExtension } from '../../lib/api'

const SAMPLE = '/samples/past-members.csv'
const MAX_ANSWERS = 10

const EXAMPLES = [
  'Why are customers leaving?',
  'Who is likely to pay late?',
  "Who won't come back to buy again?",
]

/** From a problem and a spreadsheet to answers. Nothing runs until the owner confirms the plan. */
export default function Setup({ onDone, onCancel }) {
  const api = useApi()
  const [step, setStep] = useState('file') // file | reading | confirm | learning
  const [error, setError] = useState('')
  const [dataset, setDataset] = useState(null)
  const [column, setColumn] = useState('')
  const [answers, setAnswers] = useState([])
  const [answer, setAnswer] = useState('')
  const [text, setText] = useState('')
  const [kind, setKind] = useState('churn') // a problem on the menu, 'other', or '' when unclear
  const [want, setWant] = useState('prevent') // only asked for 'other'
  const [count, setCount] = useState(null)
  const [refused, setRefused] = useState('')
  const problems = useLoad('/datasets/problems').data || []
  const problem = problems.find((p) => p.key === kind)
  const direction = problem?.direction || want

  const read = async (file) => {
    if (!file) return
    setError('')
    if (!/\.(csv|xls[xm]?)$/i.test(file.name)) {
      setError('Please choose an Excel or CSV file. In Google Sheets, use File, then Download.')
      return
    }
    setStep('reading')
    try {
      const name = withoutExtension(file.name)
      const body = new FormData()
      body.append('file', file)
      body.append('name', name)
      const uploaded = await api('/datasets', { method: 'POST', body })
      setDataset({ id: uploaded.id, name, rows: uploaded.row_count, columns: uploaded.columns.map((c) => c.name), sheet: uploaded.sheet })
      await plan(uploaded.id)
    } catch (err) {
      setError(err.message)
      setStep('file')
    }
  }

  const plan = async (datasetId) => {
    const p = await api(`/datasets/${datasetId}/plan`, { method: 'POST', body: { problem: text } })
    setRefused(p.supported ? '' : p.message)
    if (p.supported) {
      setKind(p.problem || (p.column ? 'other' : ''))
      setColumn(p.column || '')
      setAnswers(p.answers)
      setAnswer(p.answer || '')
      setCount(p.happened == null ? null : { happened: p.happened, of: p.customers })
    }
    setStep('confirm')
  }

  const askAgain = async (e) => {
    e.preventDefault()
    setError('')
    setStep('reading')
    try {
      await plan(dataset.id)
    } catch (err) {
      setError(err.message)
      setStep('confirm')
    }
  }

  const trySample = async () => {
    setError('')
    const res = await fetch(SAMPLE)
    if (!res.ok) {
      setError("Couldn't load the sample data.")
      return
    }
    read(new File([await res.blob()], 'Sample gym members.csv', { type: 'text/csv' }))
  }

  const chooseColumn = async (name) => {
    setColumn(name)
    setCount(null)
    setAnswers([])
    setAnswer('')
    setError('')
    if (!name) return
    try {
      const stats = await api(`/datasets/${dataset.id}/columns/${encodeURIComponent(name)}`)
      if (stats.unique_count < 2 || stats.unique_count > MAX_ANSWERS) {
        setError(`“${name}” doesn't look like a yes or no answer. Choose the column that says whether it happened to each customer.`)
        return
      }
      setAnswers(stats.answers || [])
    } catch (err) {
      setError(err.message)
    }
  }

  const learn = async (e) => {
    e.preventDefault()
    setError('')
    setStep('learning')
    try {
      const project = await api('/projects', {
        method: 'POST',
        body: {
          name: problem && kind !== 'churn' ? `${dataset.name}: ${problem.about}` : dataset.name,
          description: text.trim() || null,
          dataset_id: dataset.id,
          target_column: column,
          target_positive_label: answer,
          target_description: problem ? problem.key : 'outcome',
          outcome_direction: direction,
          feature_columns: dataset.columns.filter((c) => c !== column),
        },
      })
      await api(`/projects/${project.id}/train`, { method: 'POST' })
      onDone(project.id)
    } catch (err) {
      setError(err.message)
      setStep('confirm')
    }
  }

  return (
    <div className="max-w-2xl">
      <h1 className="page-title">What do you want to find out?</h1>
      <p className="page-sub">
        {step === 'confirm'
          ? `We read ${dataset.rows.toLocaleString()} customers${dataset.sheet ? ` from the sheet “${dataset.sheet}”` : ''}. ${refused ? '' : column && answer && kind ? 'Is this right?' : 'We need a little help before we start.'}`
          : 'Tell us the problem and add your past customers. You get plain answers in a minute or two.'}
      </p>

      {error && (
        <p role="alert" className="mt-6 text-sm border border-coral/40 bg-coral-soft px-4 py-3 rounded-control">
          {error}
        </p>
      )}

      {step === 'file' && (
        <>
          <ProblemBox value={text} onChange={setText} />
          <label
            htmlFor="setup-file"
            className="mt-6 flex flex-col items-center gap-3 border border-dashed border-muted/60 rounded-control px-6 py-12 text-center cursor-pointer hover:border-teal focus-within:border-teal"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault()
              read(e.dataTransfer.files?.[0])
            }}
          >
            <Upload size={26} className="text-teal" aria-hidden="true" />
            <span className="font-semibold text-ink">Choose your customer file</span>
            <span className="text-sm text-muted">Excel or CSV, from your own spreadsheet or billing system</span>
            <input id="setup-file" type="file" accept={TABLE_FILES} className="sr-only" onChange={(e) => read(e.target.files?.[0])} />
          </label>
          <p className="mt-4 text-sm text-muted">
            No file handy?{' '}
            <button type="button" onClick={trySample} className="text-teal hover:underline font-medium">
              Try it with sample data
            </button>{' '}
            from a made-up gym.
          </p>
          <FileHelp />
        </>
      )}

      {step === 'reading' && <Working text="Reading your file and your question…" />}
      {step === 'learning' && (
        <Working text="Comparing your customers to find what makes the difference…" note="Usually a minute or two. Keep this page open." />
      )}

      {step === 'confirm' && refused && (
        <form onSubmit={askAgain}>
          <p role="alert" className="mt-6 text-sm border border-mist px-4 py-3 rounded-control text-ink">{refused}</p>
          <ProblemBox value={text} onChange={setText} />
          <div className="mt-6 flex gap-3">
            <button type="submit" className="btn-primary" disabled={!text.trim()}>Try this instead</button>
            <button type="button" className="btn-ghost" onClick={() => setStep('file')}>Use another file</button>
          </div>
        </form>
      )}

      {step === 'confirm' && !refused && (
        <form onSubmit={learn} className="mt-8 space-y-6">
          {text.trim() && <p className="text-sm text-muted">You asked: “{text.trim()}”</p>}
          <div>
            <label htmlFor="setup-kind" className="block font-medium text-ink mb-1.5">What is this about?</label>
            <select id="setup-kind" className="input" value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">Choose one</option>
              {problems.map((p) => <option key={p.key} value={p.key}>{p.about}</option>)}
              <option value="other">Something else with a yes or no answer</option>
            </select>
          </div>
          {kind === 'other' && (
            <fieldset>
              <legend className="font-medium text-ink mb-1.5">Do you want it to happen more or less?</legend>
              <div className="flex gap-2">
                <Choice name="want" checked={want === 'prevent'} onChange={() => setWant('prevent')}>Less</Choice>
                <Choice name="want" checked={want === 'encourage'} onChange={() => setWant('encourage')}>More</Choice>
              </div>
            </fieldset>
          )}
          <div>
            <label htmlFor="setup-column" className="block font-medium text-ink mb-1.5">
              {problem ? `Which column says whether a customer ${problem.past}?` : 'Which column says whether it happened?'}
            </label>
            <select id="setup-column" className="input" value={column} onChange={(e) => chooseColumn(e.target.value)}>
              <option value="">Choose a column</option>
              {dataset.columns.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </div>
          {answers.length > 0 && (
            <fieldset>
              <legend className="font-medium text-ink mb-1.5">{problem ? `Which answer means they ${problem.past}?` : 'Which answer means it happened?'}</legend>
              <div className="flex flex-wrap gap-2">
                {answers.map((a) => (
                  <Choice key={a} name="answer" checked={answer === a} onChange={() => { setAnswer(a); setCount(null) }}>{a}</Choice>
                ))}
              </div>
            </fieldset>
          )}
          {count && problem && (
            <p className="text-sm text-ink">
              Read that way, {count.happened.toLocaleString()} of {count.of.toLocaleString()} customers {problem.past}.
              If that looks wrong, change the answers above.
            </p>
          )}
          {kind && direction === 'encourage' && (
            <p className="text-sm text-muted">
              You&apos;ll see which customers do this most. Lists of who to contact aren&apos;t available for this yet.
            </p>
          )}
          <div className="flex gap-3">
            <button type="submit" className="btn-primary" disabled={!kind || !column || !answer}>Show me the answers</button>
            <button type="button" className="btn-ghost" onClick={() => setStep('file')}>Use another file</button>
          </div>
        </form>
      )}
      {onCancel && step === 'file' && (
        <button type="button" className="btn-ghost mt-6" onClick={onCancel}>Cancel</button>
      )}
    </div>
  )
}

function ProblemBox({ value, onChange }) {
  return (
    <div className="mt-8">
      <label htmlFor="setup-problem" className="block font-medium text-ink mb-1.5">Your problem, in your own words</label>
      <textarea
        id="setup-problem"
        className="input min-h-[80px]"
        maxLength={500}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="For example: members keep cancelling after a few months and I don't know why"
      />
      <div className="mt-2 flex flex-wrap gap-2">
        {EXAMPLES.map((x) => (
          <button key={x} type="button" className="text-xs text-teal border border-mist rounded-control px-2.5 py-1 hover:border-teal" onClick={() => onChange(x)}>
            {x}
          </button>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted">Leave out customer names. If you leave this blank, we look at who left.</p>
    </div>
  )
}

function Choice({ name, checked, onChange, children }) {
  return (
    <label
      className={`px-4 py-2 border rounded-control text-sm cursor-pointer focus-within:ring-2 focus-within:ring-teal ${
        checked ? 'border-teal bg-teal-soft/40 text-ink' : 'border-mist text-muted hover:text-ink'
      }`}
    >
      <input type="radio" name={name} className="sr-only" checked={checked} onChange={onChange} />
      {children}
    </label>
  )
}

function Working({ text, note }) {
  return (
    <div role="status" className="mt-10 flex items-center gap-4">
      <span className="h-6 w-6 shrink-0 border-2 border-teal border-t-transparent rounded-full animate-spin" aria-hidden="true" />
      <span>
        <span className="block text-ink font-medium">{text}</span>
        {note && <span className="block text-sm text-muted mt-0.5">{note}</span>}
      </span>
    </div>
  )
}

function FileHelp() {
  const rows = [
    ['C001', 'Asha Rao', 'Monthly', '4', '2', 'Yes'],
    ['C002', 'Sam Lee', 'Yearly', '26', '9', 'No'],
  ]
  return (
    <details className="mt-8 text-sm">
      <summary className="cursor-pointer text-ink font-medium">What should the file look like?</summary>
      <div className="mt-3 text-muted space-y-3">
        <p>One row per customer. It needs a column saying whether the thing you&apos;re asking about happened, such as leaving or paying late. Include customers it happened to and customers it didn&apos;t, ideally 500 or more in total.</p>
        <div className="overflow-x-auto border border-mist">
          <table className="data-table w-full">
            <thead>
              <tr>{['Customer ID', 'Name', 'Plan', 'Months with us', 'Visits a month', 'Left'].map((h) => <th key={h} className="text-left">{h}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i}>{c}</td>)}</tr>)}
            </tbody>
          </table>
        </div>
        <p>
          Use details you knew <em>before</em> it happened, such as their plan or how often they buy.
          A name column is fine: it helps you recognise people on your lists. Knowa never predicts from names,
          phone numbers, emails or addresses, and never sends them to AI.
        </p>
      </div>
    </details>
  )
}
