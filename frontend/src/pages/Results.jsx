import { useState } from 'react'
import { Link } from 'react-router-dom'
import ProjectPicker from '../components/common/ProjectPicker'
import Badge from '../components/ui/Badge'
import EmptyState from '../components/ui/EmptyState'
import { CustomerWorth } from '../components/common/Routine'
import { day, inHundred, money, percent, useApi, useLoad, useReadyProject } from '../lib/api'

const VERDICTS = {
  works: { badge: 'safe', label: 'Yes' },
  harms: { badge: 'risk', label: 'Made it worse' },
  unclear: { badge: 'caution', label: "Can't tell" },
  not_enough_data: { badge: 'neutral', label: 'Too early' },
}

const perHundred = (v) => Math.max(0, Math.round(v * 100))

/** Did contacting customers change anything? */
export default function Results() {
  const { projects, project, pick, loading, error } = useReadyProject()
  const report = useLoad(project ? `/projects/${project.id}/results` : null)
  const data = report.data
  const story = useLoad(project ? `/projects/${project.id}/story` : null)
  const words = story.data?.words || { past: 'left', present: 'leave' }

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">Did it work?</h1>
          <p className="page-sub max-w-xl">
            We compare the customers you contacted with the ones you left alone.
          </p>
        </div>
      </div>
      {!loading && (
        <div className="mb-6">
          <ProjectPicker projects={projects} value={project?.id} onChange={pick} id="results-project" />
        </div>
      )}
      {(error || report.error) && <p role="alert" className="text-sm text-coral">{error || report.error}</p>}
      {data && data.customers_so_far === 0 && (
        <EmptyState
          title="Nothing to compare yet"
          description="Once you've contacted customers from a list and told us what happened, you'll see here whether it made a difference."
          actionLabel="See who to contact"
          actionHref="/customers"
        />
      )}
      {data && data.customers_so_far > 0 && (
        <div className="space-y-10">
          <Overall data={data} words={words} project={project} onWorth={report.reload} />
          <Actions actions={data.actions.filter((a) => SURE.includes(a.lift.verdict))} words={words} />
        </div>
      )}
      {project && project.problem_type !== 'regression' && (
        <Retraining key={project.id} projectId={project.id} />
      )}
    </div>
  )
}

const SURE = ['works', 'harms']

function headline({ verdict, lift }, words) {
  if (verdict === 'works') return `Yes. About ${Math.round(lift * 100)} fewer in every 100 ${words.past}.`
  if (verdict === 'harms') return `No, it made things worse. About ${Math.round(-lift * 100)} more in every 100 ${words.past}.`
  return "It's too early to say."
}

function Overall({ data, words, project, onWorth }) {
  const { overall, impact } = data
  const v = VERDICTS[overall.verdict]
  if (!SURE.includes(overall.verdict)) {
    return (
      <section className="surface p-6" aria-labelledby="overall-heading">
        <h2 id="overall-heading" className="font-display text-2xl font-semibold text-ink">
          {headline(overall, words)}
        </h2>
        <p className="text-sm text-muted mt-2 max-w-2xl">
          We&apos;ll show the result here once it&apos;s clear.{' '}
          {data.customers_needed > data.customers_so_far
            ? `That usually takes about ${data.customers_needed.toLocaleString()} customers. You have ${data.customers_so_far.toLocaleString()} so far.`
            : 'Keep recording what happened, including for the customers you left alone.'}
        </p>
      </section>
    )
  }
  return (
    <section className="surface p-6" aria-labelledby="overall-heading">
      <Badge variant={v.badge}>{v.label}</Badge>
      <h2 id="overall-heading" className="font-display text-2xl font-semibold text-ink mt-3">
        {headline(overall, words)}
      </h2>
        <p className="text-sm text-muted mt-2 max-w-2xl">
          {overall.verdict === 'works' &&
            `The real figure is probably between ${perHundred(overall.low)} and ${perHundred(overall.high)} in every 100.`}
          {impact && overall.verdict === 'works' && (
            <>
              {' '}That is about {Math.round(impact.prevented)} customers kept (
              {Math.round(impact.prevented_low)} to {Math.round(impact.prevented_high)})
              {impact.value != null &&
                `, worth roughly ${money(impact.value, data.currency)} (${money(impact.value_low, data.currency)} to ${money(impact.value_high, data.currency)}) a year, before costs`}
              .
            </>
          )}
        </p>

      <div className="mt-6 space-y-3 max-w-xl">
        <Bar label="You contacted" group={overall.treated} color="bg-teal" words={words} />
        <Bar label="You left alone" group={overall.holdout} color="bg-blue" words={words} />
      </div>

      {overall.verdict === 'works' && (!impact || impact.value == null) && (
        <div className="mt-6 pt-5 border-t border-mist max-w-2xl">
          <p className="text-sm text-muted">
            Tell us what a customer is worth and we&apos;ll show what contacting people saved you in money.
          </p>
          <CustomerWorth project={project} onSaved={onWorth} />
        </div>
      )}

      {overall.warnings.length > 0 && (
        <details className="mt-6 text-sm max-w-2xl">
          <summary className="cursor-pointer text-ink font-medium">How sure is this?</summary>
          <div className="mt-3 space-y-3 text-muted">
            {overall.warnings.map((w) => <p key={w}>{w}</p>)}
          </div>
        </details>
      )}
    </section>
  )
}

function Bar({ label, group, color, words }) {
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span className="text-ink">{label}</span>
        <span className="text-muted tabular-nums">
          {group.rate == null ? 'nothing recorded yet' : `${inHundred(group.rate)} in 100 ${words.past} (${group.bad} of ${group.known})`}
        </span>
      </div>
      <div className="mt-1 h-2 bg-mist rounded-sm overflow-hidden">
        <div className={`h-full ${color}`} style={{ width: `${(group.rate || 0) * 100}%` }} />
      </div>
    </div>
  )
}

function Actions({ actions, words }) {
  if (!actions.length) return null
  return (
    <section aria-labelledby="actions-heading">
      <h2 id="actions-heading" className="font-display text-lg font-semibold text-ink">What worked best</h2>
      <p className="text-sm text-muted mt-1 mb-4 max-w-2xl">
        How many {words.past} after each action, next to similar customers you left alone. Your next
        list uses this to decide what to suggest.
      </p>
      <div className="overflow-x-auto border border-mist">
        <table className="data-table w-full text-sm">
          <thead>
            <tr>
              <th className="text-left">Action</th>
              <th className="text-right">You contacted</th>
              <th className="text-right">You left alone</th>
              <th className="text-left">Did it work?</th>
            </tr>
          </thead>
          <tbody>
            {actions.map((a) => (
              <tr key={a.action_code}>
                <td className="text-ink">{a.action_name}</td>
                <td className="text-right tabular-nums">{percent(a.lift.treated.rate)}</td>
                <td className="text-right tabular-nums">{percent(a.lift.holdout.rate)}</td>
                <td>
                  <Badge variant={VERDICTS[a.lift.verdict].badge} size="xs">
                    {VERDICTS[a.lift.verdict].label}
                  </Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Retraining({ projectId }) {
  const api = useApi()
  const { data, reload } = useLoad(`/projects/${projectId}/retraining`)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (!data) return null
  const last = data.last_attempt

  const retrain = async () => {
    setBusy(true)
    setError('')
    try {
      await api(`/projects/${projectId}/retraining`, { method: 'POST' })
      reload()
    } catch (err) {
      setError(err.message)
    }
    setBusy(false)
  }

  return (
    <section className="mt-10 border-t border-mist pt-8" aria-labelledby="retrain-heading">
      <h2 id="retrain-heading" className="font-display text-lg font-semibold text-ink">
        Keep the predictions up to date
      </h2>
      <p className="text-sm text-muted mt-1 max-w-2xl">
        Your customers change over time. We can learn again from what you&apos;ve recorded, and only
        switch if the new version is clearly better.
      </p>
      <p className="text-sm text-ink mt-3">
        So far: {data.new_since_last_attempt} of the {data.needed} new records needed. Only customers you
        didn&apos;t contact count, once you&apos;ve told us what happened to nearly all of them.
      </p>
      {last && (
        <p className="text-sm text-muted mt-2 max-w-2xl">
          Last tried {day(last.ran_at)}:{' '}
          {last.promoted
            ? 'the new version was better and is now in use.'
            : 'the new version wasn’t clearly better, so we kept the old one.'}
        </p>
      )}
      {error && <p role="alert" className="text-sm text-coral mt-2">{error}</p>}
      <button type="button" className="btn-secondary mt-4" disabled={!data.ready || busy} onClick={retrain}>
        {busy ? 'Learning…' : 'Learn again'}
      </button>
      <Link to="/monitoring" className="ml-4 text-sm text-teal hover:underline">Details</Link>
    </section>
  )
}
