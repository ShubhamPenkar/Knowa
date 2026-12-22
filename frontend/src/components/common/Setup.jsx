import { useState } from 'react'
import { Upload } from 'lucide-react'
import { csvColumns, useApi } from '../../lib/api'

const SAMPLE = '/samples/past-members.csv'
const MAX_ANSWERS = 10

/** From a spreadsheet to answers: choose a file, confirm who left, done. */
export default function Setup({ onDone, onCancel }) {
  const api = useApi()
  const [step, setStep] = useState('file') // file | reading | confirm | learning
  const [error, setError] = useState('')
  const [dataset, setDataset] = useState(null)
  const [column, setColumn] = useState('')
  const [answers, setAnswers] = useState([])
  const [answer, setAnswer] = useState('')

  const read = async (file) => {
    if (!file) return
    setError('')
    if (!/\.csv$/i.test(file.name)) {
      setError('Please choose a CSV file. In Excel or Google Sheets, use Save as or Download, then CSV.')
      return
    }
    setStep('reading')
    try {
      const name = file.name.replace(/\.csv$/i, '')
      const body = new FormData()
      body.append('file', file)
      body.append('name', name)
      const uploaded = await api('/datasets', { method: 'POST', body })
      setDataset({ id: uploaded.id, name, rows: uploaded.row_count, columns: await csvColumns(file) })
      const guess = await api(`/datasets/${uploaded.id}/who-left`)
      setColumn(guess.column || '')
      setAnswers(guess.answers)
      setAnswer(guess.left || '')
      setStep('confirm')
    } catch (err) {
      setError(err.message)
      setStep('file')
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
    setAnswers([])
    setAnswer('')
    setError('')
    if (!name) return
    try {
      const stats = await api(`/datasets/${dataset.id}/columns/${encodeURIComponent(name)}`)
      if (stats.unique_count < 2 || stats.unique_count > MAX_ANSWERS) {
        setError(`“${name}” doesn't look like a yes or no answer. Choose the column that says whether each customer left.`)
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
          name: dataset.name,
          dataset_id: dataset.id,
          target_column: column,
          target_positive_label: answer,
          target_description: 'churn',
          outcome_direction: 'prevent',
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
      <h1 className="page-title">Find out why customers leave</h1>
      <p className="page-sub">
        {step === 'confirm'
          ? `We read ${dataset.rows.toLocaleString()} customers. ${column ? 'Is this right?' : 'One question before we start.'}`
          : 'Upload a list of past customers, including who left. You get plain answers in a minute or two.'}
      </p>

      {error && (
        <p role="alert" className="mt-6 text-sm border border-coral/40 bg-coral-soft px-4 py-3 rounded-control">
          {error}
        </p>
      )}

      {step === 'file' && (
        <>
          <label
            htmlFor="setup-file"
            className="mt-8 flex flex-col items-center gap-3 border border-dashed border-muted/60 rounded-control px-6 py-12 text-center cursor-pointer hover:border-teal focus-within:border-teal"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault()
              read(e.dataTransfer.files?.[0])
            }}
          >
            <Upload size={26} className="text-teal" aria-hidden="true" />
            <span className="font-semibold text-ink">Choose your customer file</span>
            <span className="text-sm text-muted">A CSV file, saved from Excel, Google Sheets or your billing system</span>
            <input id="setup-file" type="file" accept=".csv" className="sr-only" onChange={(e) => read(e.target.files?.[0])} />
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

      {step === 'reading' && <Working text="Reading your file…" />}
      {step === 'learning' && (
        <Working text="Comparing the customers who left with the ones who stayed…" note="Usually a minute or two. Keep this page open." />
      )}

      {step === 'confirm' && (
        <form onSubmit={learn} className="mt-8 space-y-6">
          <div>
            <label htmlFor="setup-column" className="block font-medium text-ink mb-1.5">
              Which column says whether a customer left?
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
              <legend className="font-medium text-ink mb-1.5">Which answer means they left?</legend>
              <div className="flex flex-wrap gap-2">
                {answers.map((a) => (
                  <label
                    key={a}
                    className={`px-4 py-2 border rounded-control text-sm cursor-pointer focus-within:ring-2 focus-within:ring-teal ${
                      answer === a ? 'border-teal bg-teal-soft/40 text-ink' : 'border-mist text-muted hover:text-ink'
                    }`}
                  >
                    <input type="radio" name="answer" className="sr-only" checked={answer === a} onChange={() => setAnswer(a)} />
                    {a}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          <div className="flex gap-3">
            <button type="submit" className="btn-primary" disabled={!column || !answer}>Show me the answers</button>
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
    ['C001', 'Monthly', '4', '2', 'Yes'],
    ['C002', 'Yearly', '26', '9', 'No'],
  ]
  return (
    <details className="mt-8 text-sm">
      <summary className="cursor-pointer text-ink font-medium">What should the file look like?</summary>
      <div className="mt-3 text-muted space-y-3">
        <p>One row per customer. Include customers who left and customers who stayed, ideally 500 or more in total.</p>
        <div className="overflow-x-auto border border-mist">
          <table className="data-table w-full">
            <thead>
              <tr>{['Customer ID', 'Plan', 'Months with us', 'Visits a month', 'Left'].map((h) => <th key={h} className="text-left">{h}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i}>{c}</td>)}</tr>)}
            </tbody>
          </table>
        </div>
        <p>
          Use details you knew <em>before</em> the customer left, such as their plan or how often they buy.
          Leave out names, phone numbers and emails.
        </p>
      </div>
    </details>
  )
}
