import { useState } from 'react'
import { percent, useApi } from '../../lib/api'

/** How far the model can be trusted, and the choices that shape it. */
export default function ModelReport({ project, columns = [], onSaved }) {
  const api = useApi()
  const e = project.active_model?.evaluation
  const [form, setForm] = useState({
    outcome_direction: project.outcome_direction || 'prevent',
    time_column: project.time_column || '',
    allow_sensitive_features: Boolean(project.allow_sensitive_features),
  })
  const [message, setMessage] = useState('')
  const set = (key, value) => {
    setMessage('')
    setForm((f) => ({ ...f, [key]: value }))
  }

  const save = async (event) => {
    event.preventDefault()
    try {
      await api(`/projects/${project.id}`, {
        method: 'PATCH',
        body: { ...form, time_column: form.time_column || null },
      })
      setMessage('Saved. Data choices apply the next time you train.')
      onSaved?.()
    } catch (err) {
      setMessage(err.message)
    }
  }

  const unfair = (e?.fairness || []).filter((f) => f.review)

  return (
    <section className="surface p-6 mb-8 grid lg:grid-cols-2 gap-8" aria-labelledby="model-report">
      <div>
        <h2 id="model-report" className="font-display text-lg font-semibold text-ink">
          Can you rely on this model?
        </h2>
        {!e?.brier ? (
          <p className="text-sm text-muted mt-2">
            This model was trained before these checks existed. Train it again to see them.
          </p>
        ) : (
          <ul className="mt-3 space-y-3 text-sm text-ink">
            <li>
              {e.useful
                ? `Yes, it predicts better than quoting the average rate for everyone (${percent(e.skill)} less error).`
                : 'Not really. It barely beats quoting the average rate for everyone, so don’t spend money on its ranking.'}
            </li>
            <li>
              When it gives a percentage, the real rate is off by {(e.calibration_error * 100).toFixed(1)}{' '}
              points on average.
            </li>
            <li className="text-muted">
              Checked on {e.n_test.toLocaleString()}{' '}
              {e.split === 'time' ? 'of the newest records' : 'randomly chosen records'} it never saw.
              {e.split !== 'time' && ' Choosing a date column gives a more realistic check.'}
            </li>
            {e.excluded_sensitive?.length > 0 && (
              <li className="text-muted">Left out on purpose: {e.excluded_sensitive.join(', ')}.</li>
            )}
            {e.left_out?.length > 0 && (
              <li className="text-muted">
                Left out: {e.left_out.join(', ')}. It predicts the outcome so well on its own that it may only be known afterwards.
              </li>
            )}
            {(e.giveaways || []).map((g) => (
              <li key={g.column} className="text-[#f5b838]">
                Check “{g.column}”: it predicts the outcome suspiciously well on its own. If you only know it
                after the outcome happens, remove it and train again, or the scores above are too good to be true.
              </li>
            ))}
            {unfair.map((f) => (
              <li key={f.attribute} className="text-[#f5b838]">
                Uneven by {f.attribute}: it catches{' '}
                {f.groups
                  .filter((g) => g.caught_rate != null)
                  .map((g) => `${percent(g.caught_rate)} of real cases for ${g.group}`)
                  .join(', ')}
                .
              </li>
            ))}
          </ul>
        )}
      </div>

      <form onSubmit={save} className="space-y-4 text-sm">
        <div>
          <label htmlFor="direction" className="block font-medium text-ink mb-1">This outcome is something to</label>
          <select id="direction" className="input" value={form.outcome_direction} onChange={(ev) => set('outcome_direction', ev.target.value)}>
            <option value="prevent">Prevent (like cancelling)</option>
            <option value="encourage">Encourage (like buying)</option>
          </select>
        </div>
        <div>
          <label htmlFor="time-column" className="block font-medium text-ink mb-1">Date column for testing</label>
          <select id="time-column" className="input" value={form.time_column} onChange={(ev) => set('time_column', ev.target.value)}>
            <option value="">None (test on random records)</option>
            {columns.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        <label className="flex items-start gap-2 text-ink">
          <input
            type="checkbox"
            className="mt-1"
            checked={form.allow_sensitive_features}
            onChange={(ev) => set('allow_sensitive_features', ev.target.checked)}
          />
          <span>
            Let the model use sensitive details such as age or gender
            <span className="block text-xs text-muted">
              Off by default. Treating customers differently by these can be illegal.
            </span>
          </span>
        </label>
        <div className="flex items-center gap-3">
          <button type="submit" className="btn-secondary">Save</button>
          <span role="status" className="text-muted">{message}</span>
        </div>
      </form>
    </section>
  )
}
