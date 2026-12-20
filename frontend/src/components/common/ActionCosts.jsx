import { useState } from 'react'
import { percent, useApi, useLoad } from '../../lib/api'

/** What each action costs, and whether its effect is a guess or a measurement. */
export default function ActionCosts({ projectId }) {
  const api = useApi()
  const { data, error, loading, reload } = useLoad(`/projects/${projectId}/action-costs`)
  const [edits, setEdits] = useState({})
  const [message, setMessage] = useState('')
  const actions = data || []
  const changed = Object.entries(edits).filter(([, v]) => v !== '' && Number(v) >= 0)

  const save = async (e) => {
    e.preventDefault()
    try {
      await api(`/projects/${projectId}/action-costs`, {
        method: 'PUT',
        body: { costs: Object.fromEntries(changed.map(([k, v]) => [k, Number(v)])) },
      })
      setEdits({})
      setMessage('Costs saved')
      reload()
    } catch (err) {
      setMessage(err.message)
    }
  }

  return (
    <form onSubmit={save} className="surface p-6">
      <h2 className="font-display text-lg font-semibold text-ink">Your actions</h2>
      <p className="text-sm text-muted mt-1 mb-4">
        Enter what each action costs you per customer, in the same currency as customer value.
        Until you do, the list uses placeholder costs.
      </p>
      {error && <p className="text-sm text-coral">{error}</p>}
      {loading && !data && <div className="skeleton h-24 w-full" />}
      {actions.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-xs text-muted">
              <th className="text-left font-medium pb-2">Action</th>
              <th className="text-left font-medium pb-2">Expected drop in risk</th>
              <th className="text-left font-medium pb-2">Cost each</th>
            </tr>
          </thead>
          <tbody>
            {actions.map((a) => (
              <tr key={a.action_code} className="border-t border-mist">
                <td className="py-2 pr-3 text-ink">{a.action_name}</td>
                <td className="py-2 pr-3 text-muted tabular-nums">
                  {percent(a.expected_reduction)} {a.evidence && a.evidence.verdict !== 'not_enough_data' ? '(measured)' : '(assumed)'}
                </td>
                <td className="py-2">
                  <input
                    type="number"
                    min="0"
                    step="any"
                    aria-label={`Cost of ${a.action_name}`}
                    className="input w-24 py-1"
                    placeholder={a.cost_source === 'assumed' ? `${a.unit_cost}?` : ''}
                    value={edits[a.action_code] ?? (a.cost_source === 'set' ? a.unit_cost : '')}
                    onChange={(e) => {
                      setMessage('')
                      setEdits((x) => ({ ...x, [a.action_code]: e.target.value }))
                    }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="mt-4 flex items-center gap-3">
        <button type="submit" className="btn-secondary" disabled={!changed.length}>
          Save costs
        </button>
        <span role="status" className="text-sm text-muted">{message}</span>
      </div>
    </form>
  )
}
