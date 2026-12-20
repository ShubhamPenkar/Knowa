import { useState } from 'react'
import { Link } from 'react-router-dom'
import ProjectPicker from '../components/common/ProjectPicker'
import Badge from '../components/ui/Badge'
import EmptyState from '../components/ui/EmptyState'
import { day, money, percent, useApi, useLoad, useReadyProject } from '../lib/api'

const VERDICTS = {
  works: { badge: 'safe', label: 'Working' },
  harms: { badge: 'risk', label: 'Making it worse' },
  unclear: { badge: 'caution', label: 'No clear effect' },
  not_enough_data: { badge: 'neutral', label: 'Too early to tell' },
}

const points = (v) => `${Math.abs(v * 100).toFixed(1)} points`
const range = (low, high) => `${(low * 100).toFixed(1)} to ${(high * 100).toFixed(1)} points`

/** Did contacting customers change anything? */
export default function Results() {
  const { projects, project, pick, loading, error } = useReadyProject()
  const report = useLoad(project ? `/projects/${project.id}/results` : null)
  const data = report.data

  return (
    <div className="page">
      <div className="page-header">
        <div>
          <h1 className="page-title">Results</h1>
          <p className="page-sub max-w-xl">
            Whether contacting customers made a difference, judged against the holdout group you
            left alone.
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
          description="Load a customer list with a holdout group. Once you record what happened, the comparison appears here."
          actionLabel="Load customers"
          actionHref="/customers"
        />
      )}
      {data && data.customers_so_far > 0 && (
        <div className="space-y-10">
          <Overall data={data} />
          <Actions actions={data.actions} />
        </div>
      )}
      {project && project.problem_type !== 'regression' && (
        <Retraining key={project.id} projectId={project.id} />
      )}
    </div>
  )
}

function headline({ verdict, lift }) {
  if (verdict === 'works') return `Contact cut the bad-outcome rate by ${points(lift)}.`
  if (verdict === 'harms') return `Contacted customers did worse, by ${points(lift)}.`
  if (verdict === 'unclear') return 'So far, contact has made no clear difference.'
  return 'Not enough outcomes yet to judge.'
}

function Overall({ data }) {
  const { overall, impact } = data
  const v = VERDICTS[overall.verdict]
  return (
    <section className="surface p-6" aria-labelledby="overall-heading">
      <Badge variant={v.badge}>{v.label}</Badge>
      <h2 id="overall-heading" className="font-display text-2xl font-semibold text-ink mt-3">
        {headline(overall)}
      </h2>
      {overall.verdict === 'not_enough_data' ? (
        <p className="text-sm text-muted mt-2 max-w-2xl">
          Each group needs at least 30 known outcomes. Contacted: {overall.treated.known}. Holdout:{' '}
          {overall.holdout.known}.
        </p>
      ) : (
        <p className="text-sm text-muted mt-2 max-w-2xl">
          The true effect is probably {range(overall.low, overall.high)}.
          {impact && overall.verdict === 'works' && (
            <>
              {' '}That is about {Math.round(impact.prevented)} customers kept (
              {Math.round(impact.prevented_low)} to {Math.round(impact.prevented_high)})
              {impact.value != null &&
                `, worth roughly ${money(impact.value)} (${money(impact.value_low)} to ${money(impact.value_high)}) before costs`}
              .
            </>
          )}
        </p>
      )}

      <div className="mt-6 space-y-3 max-w-xl">
        <Bar label="Contacted" group={overall.treated} color="bg-teal" />
        <Bar label="Holdout" group={overall.holdout} color="bg-blue" />
      </div>

      {overall.warnings.map((w) => (
        <p key={w} className="mt-4 text-sm text-[#f5b838] max-w-2xl">{w}</p>
      ))}
      {data.customers_needed != null && overall.verdict !== 'works' && overall.verdict !== 'harms' && (
        <p className="mt-4 text-sm text-muted max-w-2xl">
          To reliably detect a typical campaign (15% fewer bad outcomes) you need about{' '}
          {data.customers_needed.toLocaleString()} customers at this holdout size. You have{' '}
          {data.customers_so_far.toLocaleString()}.
        </p>
      )}
    </section>
  )
}

function Bar({ label, group, color }) {
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span className="text-ink">{label}</span>
        <span className="text-muted tabular-nums">
          {group.rate == null ? 'no outcomes yet' : `${percent(group.rate, 1)} had the bad outcome (${group.bad} of ${group.known})`}
        </span>
      </div>
      <div className="mt-1 h-2 bg-mist rounded-sm overflow-hidden">
        <div className={`h-full ${color}`} style={{ width: `${(group.rate || 0) * 100}%` }} />
      </div>
    </div>
  )
}

function Actions({ actions }) {
  return (
    <section aria-labelledby="actions-heading">
      <h2 id="actions-heading" className="font-display text-lg font-semibold text-ink">By action</h2>
      <p className="text-sm text-muted mt-1 mb-4 max-w-2xl">
        Each action is compared with holdout customers who were due the same action. New lists use
        these results to choose what to recommend.
      </p>
      <div className="overflow-x-auto border border-mist">
        <table className="data-table w-full text-sm">
          <thead>
            <tr>
              <th className="text-left">Action</th>
              <th className="text-right">Contacted</th>
              <th className="text-right">Holdout</th>
              <th className="text-left">Fewer bad outcomes by</th>
              <th className="text-left">Verdict</th>
            </tr>
          </thead>
          <tbody>
            {actions.map((a) => (
              <tr key={a.action_code}>
                <td className="text-ink">{a.action_name}</td>
                <td className="text-right tabular-nums">{percent(a.lift.treated.rate, 1)}</td>
                <td className="text-right tabular-nums">{percent(a.lift.holdout.rate, 1)}</td>
                <td className="tabular-nums">
                  {a.lift.verdict === 'not_enough_data' ? '—' : range(a.lift.low, a.lift.high)}
                </td>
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
        Keeping the model current
      </h2>
      <p className="text-sm text-muted mt-1 max-w-2xl">
        A new model is trained on outcomes from customers you didn&apos;t contact, then tested
        against the current one on customers neither has seen. It only takes over if it is clearly
        better.
      </p>
      <p className="text-sm text-ink mt-3">
        {data.new_since_last_attempt} new outcomes since the last try ({data.needed} needed).
      </p>
      {last && (
        <p className="text-sm text-muted mt-2 max-w-2xl">
          Last tried {day(last.ran_at)}:{' '}
          {last.promoted
            ? 'the new model was better and is now in use.'
            : 'the new model wasn’t clearly better, so the current one stayed.'}{' '}
          Average error {last.champion_brier} for the old model and {last.challenger_brier} for the
          new one, on {last.n_compared} customers.
        </p>
      )}
      {error && <p role="alert" className="text-sm text-coral mt-2">{error}</p>}
      <button type="button" className="btn-secondary mt-4" disabled={!data.ready || busy} onClick={retrain}>
        {busy ? 'Training and comparing…' : 'Try a new model'}
      </button>
      <Link to="/monitoring" className="ml-4 text-sm text-teal hover:underline">Model details</Link>
    </section>
  )
}
