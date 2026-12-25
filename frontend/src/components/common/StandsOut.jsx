import { useEffect, useState } from 'react'
import { inHundred, useLoad } from '../../lib/api'
import PeopleChart, { HowToRead, timesAsOften } from './PeopleChart'

/** One difference between groups: what it means in a sentence, then the picture. */
export function Difference({ finding: f, words }) {
  const [all, setAll] = useState(false)
  const { highest: high, lowest: low } = f
  const groups = f.groups || [high, low]
  const shown = all ? groups : [high, low]
  return (
    <li className="surface p-5">
      <h3 className="font-display text-base font-semibold text-ink">{f.label}</h3>
      <p className="mt-1 text-sm text-ink leading-relaxed">
        {low.rate > 0 ? (
          <>
            “{high.text}” {words.past} <strong>{timesAsOften(high.rate, low.rate)}</strong> “{low.text}”.
          </>
        ) : (
          <>Nobody in “{low.text}” {words.past}, unlike “{high.text}”.</>
        )}
      </p>
      <PeopleChart
        className="mt-3"
        explain={false}
        chart={{ bars: shown.map((g) => ({ label: g.text, value: g.rate, n: g.n })) }}
      />
      {groups.length > 2 && (
        <button type="button" className="mt-2 text-xs text-teal hover:underline" onClick={() => setAll(!all)}>
          {all ? 'Show only the biggest difference' : `Show all ${groups.length} groups`}
        </button>
      )}
    </li>
  )
}

/** What a file says about one yes/no question, without any statistics to read. */
export default function StandsOut({ datasets }) {
  const [file, setFile] = useState(datasets[0]?.id)
  const [outcome, setOutcome] = useState('')
  useEffect(() => setOutcome(''), [file])
  useEffect(() => {
    if (!datasets.some((d) => d.id === file)) setFile(datasets[0]?.id)
  }, [datasets, file])
  const query = outcome ? `?outcome=${encodeURIComponent(outcome)}` : ''
  const { data, error, loading } = useLoad(file ? `/datasets/${file}/stands-out${query}` : null)

  if (!file) return <p className="text-sm text-muted">Add a file to see what stands out in it.</p>

  const picker = (
    <div className="flex flex-wrap gap-4 mb-8">
      {datasets.length > 1 && (
        <label className="text-sm text-muted">
          File
          <select className="input mt-1" value={file} onChange={(e) => setFile(e.target.value)}>
            {datasets.map((d) => (
              <option key={d.id} value={d.id}>{d.name}</option>
            ))}
          </select>
        </label>
      )}
      {data?.choices.length > 0 && (data.choices.length > 1 || !data.outcome) && (
        <label className="text-sm text-muted">
          What do you want to understand?
          <select className="input mt-1" value={data.outcome || ''} onChange={(e) => setOutcome(e.target.value)}>
            {!data.outcome && <option value="">Choose…</option>}
            {data.choices.map((c) => (
              <option key={c.column} value={c.column}>{c.label}</option>
            ))}
          </select>
        </label>
      )}
    </div>
  )

  if (error) return <>{picker}<p role="alert" className="text-sm text-coral">{error}</p></>
  if (!data) return <p role="status" className="text-sm text-muted">Looking through your file…</p>
  if (!data.outcome) {
    return (
      <>
        {picker}
        <p className="text-sm text-muted max-w-2xl">
          {data.choices.length
            ? 'Choose what you want to understand, and Knowa shows which customers it happened to most.'
            : 'This file has no column with a yes or no answer, such as whether each customer left, so there is nothing to compare.'}
        </p>
      </>
    )
  }

  const { words, findings } = data
  return (
    <div className={loading ? 'opacity-60' : ''} aria-busy={loading}>
      {picker}
      <h2 className="font-display text-2xl font-semibold text-ink">
        {inHundred(data.rate)} in every 100 customers {words.past}.
      </h2>
      <p className="mt-1 text-sm text-muted">
        That is {data.had_outcome.toLocaleString()} of {data.customers.toLocaleString()}.{' '}
        {findings.length
          ? 'These are the biggest differences between them and everyone else.'
          : 'No single detail in this file clearly separates them from everyone else.'}
      </p>
      {findings.length > 0 && <HowToRead words={words} className="mt-1 text-sm text-muted" />}
      <ul className="mt-5 grid lg:grid-cols-2 gap-4 items-start">
        {findings.map((f) => (
          <Difference key={f.column} finding={f} words={words} />
        ))}
      </ul>
      {findings.length > 0 && (
        <p className="mt-4 text-sm text-muted max-w-2xl">
          These things go together. They don&apos;t prove that one causes the other.
        </p>
      )}
    </div>
  )
}
