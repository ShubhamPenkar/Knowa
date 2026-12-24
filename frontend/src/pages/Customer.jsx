import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { useToast } from '../components/ui/Toast'
import { DraftMessage, useAiHelp } from '../components/common/AiHelp'
import { callThem, idBeside, day, inHundred, money, useApi, useLoad } from '../lib/api'

/** One customer: how likely they are to leave, why, what to do, and what happened. */
export default function Customer() {
  const { predictionId } = useParams()
  const [params] = useSearchParams()
  const projectId = params.get('project')
  const { data: c, error, reload } = useLoad(`/projects/${projectId}/customers/${predictionId}`)
  const fromFollowUps = params.get('from') === 'follow-ups'

  return (
    <div className="page max-w-3xl">
      <Link
        to={fromFollowUps ? '/follow-ups' : `/customers?project=${projectId}`}
        className="inline-flex items-center gap-1.5 text-sm text-teal hover:underline mb-5"
      >
        <ArrowLeft size={14} /> {fromFollowUps ? 'Follow-ups' : 'Who to contact'}
      </Link>
      {error && (
        <p role="alert" className="text-sm border border-coral/40 bg-coral-soft px-4 py-3 rounded-control">
          {error}
        </p>
      )}
      {c && <Details customer={c} projectId={projectId} reload={reload} />}
    </div>
  )
}

function Details({ customer: c, projectId, reload }) {
  const { past, present } = c.words
  const ai = useAiHelp()
  const contacting = c.arm !== 'holdout' && c.action && !c.actual_outcome
  return (
    <>
      <h1 className="page-title">{callThem(c)}</h1>
      {idBeside(c) && <p className="mt-1 text-sm text-muted">{idBeside(c)}</p>}
      {c.probability != null && (
        <p className="page-sub">
          Out of 100 customers like this, about {inHundred(c.probability)} {present}.
          {c.low_confidence && ' We are less sure than usual about this one.'}
        </p>
      )}

      {c.happened_before && <p className="mt-4 text-sm text-ink">Your file says they {past} before.</p>}

      {c.reasons.length > 0 && (
        <section className="mt-8" aria-labelledby="why">
          <h2 id="why" className="font-display text-lg font-semibold text-ink mb-3">Warning signs</h2>
          <ul className="border border-mist divide-y divide-mist">
            {c.reasons.map((r) => (
              <li key={r.label} className="px-5 py-3.5 text-sm">
                <strong className="text-ink">{r.label}: {r.value}</strong>
                {r.rate != null && (
                  <p className="text-muted mt-0.5">
                    Past customers in the “{r.group}” group: {inHundred(r.rate)} in 100 {past}.
                  </p>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="mt-8 surface p-6" aria-labelledby="next">
        <h2 id="next" className="font-display text-lg font-semibold text-ink mb-2">
          {c.arm === 'holdout' ? 'Leave this customer alone for now' : c.action?.name || 'Nothing to do right now'}
        </h2>
        {c.arm === 'holdout' ? (
          <p className="text-sm text-muted">
            We picked them at random to compare with the customers you contact. That is how you find
            out whether contacting people helps.
          </p>
        ) : (
          <p className="text-sm text-muted">
            {c.action?.description || 'Contacting them is unlikely to be worth the cost.'}
          </p>
        )}
        <Progress customer={c} projectId={projectId} reload={reload} />
      </section>

      {ai && contacting && <DraftMessage projectId={projectId} predictionId={c.prediction_id} />}

      <details className="mt-8 text-sm">
        <summary className="cursor-pointer text-ink font-medium">Everything on file</summary>
        <dl className="mt-3 grid grid-cols-2 sm:grid-cols-3 gap-4">
          {c.details.map((d) => (
            <div key={d.label}>
              <dt className="text-xs text-muted">{d.label}</dt>
              <dd className="text-ink">{d.value}</dd>
            </div>
          ))}
          {c.customer_value != null && (
            <div>
              <dt className="text-xs text-muted">Worth to you</dt>
              <dd className="text-ink">{money(c.customer_value)}</dd>
            </div>
          )}
        </dl>
      </details>
    </>
  )
}

function Progress({ customer: c, projectId, reload }) {
  const api = useApi()
  const toast = useToast()
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const { past, present } = c.words
  const stayed = `Didn't ${present.replace(/^are /, 'become ')}`

  const send = async (path, body, message) => {
    setBusy(true)
    try {
      await api(`/projects/${projectId}${path}`, { method: 'POST', body })
      toast.success(message)
      setNote('')
      reload()
    } catch (err) {
      toast.error(err.message)
    }
    setBusy(false)
  }
  const checkIn = (body, message) =>
    send(`/decisions/${c.follow_up.id}/check-in`, { notes: note.trim() || null, schedule_next: false, ...body }, message)

  const notes = c.follow_up?.notes && (
    <div className="mt-5 text-sm">
      <h3 className="font-medium text-ink mb-1">Notes</h3>
      {c.follow_up.notes.split('\n---\n').map((n) => (
        <p key={n} className="text-muted whitespace-pre-wrap">{n.replace(/^\[[^\]]*\]\s*/, '')}</p>
      ))}
    </div>
  )

  if (c.actual_outcome === 'positive' || c.actual_outcome === 'negative') {
    return (
      <>
        <p className="mt-5 text-sm text-ink">
          What happened: <strong>{c.actual_outcome === 'positive' ? `They ${past}` : stayed}</strong>
        </p>
        {notes}
      </>
    )
  }
  if (c.follow_up?.open) {
    return (
      <>
        {notes}
        <label htmlFor="note" className="block mt-5 text-sm font-medium text-ink mb-1">Add a note</label>
        <textarea
          id="note"
          rows={2}
          className="input w-full"
          placeholder="Called them, they want a later class"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <button type="button" className="btn-primary mt-3" disabled={busy || !note.trim()} onClick={() => checkIn({}, 'Note saved')}>
          Save note
        </button>
        <div className="mt-6 pt-5 border-t border-mist">
          <p className="text-sm text-ink mb-3">
            {c.follow_up.check_back ? `Around ${day(c.follow_up.check_back)}, tell` : 'Tell'} us what happened:
          </p>
          <div className="flex flex-wrap gap-3">
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => checkIn({ actual_outcome: 'negative', close: true }, 'Saved')}>
              {stayed}
            </button>
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => checkIn({ actual_outcome: 'positive', close: true }, 'Saved')}>
              They {past}
            </button>
          </div>
        </div>
      </>
    )
  }
  if (c.arm === 'treat' && c.list_id && !c.follow_up) {
    return (
      <button
        type="button"
        className="btn-primary mt-5"
        disabled={busy}
        onClick={() => send(`/lists/${c.list_id}/follow-ups`, { prediction_ids: [c.prediction_id] }, 'Moved to follow-ups')}
      >
        I&apos;ve contacted them
      </button>
    )
  }
  return notes || null
}
