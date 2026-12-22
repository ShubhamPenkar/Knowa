import { useState } from 'react'
import { inHundred } from '../../lib/api'

// One hue for a single series; checked against the dark surface with the dataviz validator.
const BAR = '#00A898'
// Room kept at the right of every bar for its "35 in 100" label
const LABEL_ROOM = '4.75rem'

/**
 * Ranked horizontal bars of "how many in 100", with an optional dashed average.
 * Knowa supplies every number; the chart only draws them.
 */
export default function AnswerChart({ chart, words }) {
  const [active, setActive] = useState(null)
  const values = [...chart.bars.map((b) => b.value), chart.reference?.value ?? 0]
  const top = Math.max(...values, 0.01) * 1.12
  const at = (v) => `${Math.min(100, (v / top) * 100)}%`
  const verb = words?.past || 'left'
  const describe = (b) =>
    `${b.label}: ${inHundred(b.value)} in 100 ${verb}${b.n ? `, of ${b.n.toLocaleString()} customers` : ''}`

  return (
    <figure className="mt-4 border border-mist rounded-control p-4">
      <figcaption className="mb-3">
        <span className="block text-sm font-medium text-ink">{chart.title}</span>
        {chart.subtitle && <span className="block text-xs text-muted mt-0.5">{chart.subtitle}</span>}
      </figcaption>

      <div className="relative" role="list">
        {chart.reference && (
          <div
            className="absolute top-0 bottom-0 pointer-events-none z-10"
            style={{ left: `calc(40% + 0.75rem + (60% - 0.75rem - ${LABEL_ROOM}) * ${chart.reference.value / top})` }}
            aria-hidden="true"
          >
            <div className="h-full border-l-[1.5px] border-dashed border-muted" />
          </div>
        )}
        {chart.bars.map((b, i) => (
          <div
            key={b.label}
            role="listitem"
            tabIndex={0}
            aria-label={describe(b)}
            className="relative flex items-center gap-3 py-1.5 outline-none focus-visible:ring-1 focus-visible:ring-teal rounded"
            onPointerEnter={() => setActive(i)}
            onPointerLeave={() => setActive(null)}
            onFocus={() => setActive(i)}
            onBlur={() => setActive(null)}
          >
            <span className="w-[40%] shrink-0 text-xs text-muted truncate" title={b.label}>{b.label}</span>
            <span className="relative flex-1 h-5">
              <span className="absolute inset-y-0 left-0 flex items-center" style={{ right: LABEL_ROOM }}>
                <span
                  className="h-5 shrink-0 rounded-r-[4px]"
                  style={{ width: at(b.value), minWidth: 2, background: BAR }}
                />
                <span className="ml-2 text-xs text-ink tabular-nums whitespace-nowrap">
                  {inHundred(b.value)} in 100
                </span>
              </span>
            </span>
            {active === i && (
              <span
                role="tooltip"
                className="absolute right-0 -top-7 z-20 bg-surface border border-mist rounded px-2 py-1 text-xs text-ink whitespace-nowrap shadow"
              >
                <strong>{inHundred(b.value)} in 100</strong> {verb}
                {b.n ? <span className="text-muted"> · of {b.n.toLocaleString()}</span> : null}
              </span>
            )}
          </div>
        ))}
      </div>

      {chart.reference && (
        <p className="mt-2 text-xs text-muted flex items-center gap-2">
          <span className="inline-block w-5 border-t-[1.5px] border-dashed border-muted" aria-hidden="true" />
          {chart.reference.label}: {inHundred(chart.reference.value)} in 100
        </p>
      )}

      <details className="mt-2 text-xs">
        <summary className="cursor-pointer text-muted hover:text-ink">Show as a table</summary>
        <table className="mt-2 w-full">
          <thead>
            <tr className="text-muted text-left">
              <th className="font-normal py-1">Group</th>
              <th className="font-normal py-1 text-right">In 100, how many {verb}</th>
              <th className="font-normal py-1 text-right">Customers</th>
            </tr>
          </thead>
          <tbody>
            {[...chart.bars, ...(chart.reference ? [{ ...chart.reference, n: null }] : [])].map((b) => (
              <tr key={b.label} className="border-t border-mist text-ink">
                <td className="py-1">{b.label}</td>
                <td className="py-1 text-right tabular-nums">{inHundred(b.value)}</td>
                <td className="py-1 text-right tabular-nums">{b.n ? b.n.toLocaleString() : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}
