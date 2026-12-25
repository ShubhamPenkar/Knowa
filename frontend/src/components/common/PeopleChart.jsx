import { useId } from 'react'
import { inHundred } from '../../lib/api'

// Checked against the dark surface with the dataviz validator
const DID = '#00A898'
const EVERYONE = '#9A948A'
const DID_NOT = '#46403A'
const STEP = 15
const BODY = 11

/** Ten people, coloured in up to the rate. 0.33 colours three and a third. */
function People({ value, color }) {
  const id = useId()
  const whole = Math.min(10, Math.floor(value * 10))
  const filled = whole * STEP + (value * 10 - whole) * BODY
  const row = Array.from({ length: 10 }, (_, i) => (
    <g key={i} transform={`translate(${i * STEP} 0)`}>
      <circle cx={BODY / 2} cy="4" r="3.6" />
      <path d={`M0 21 V14 a5 5 0 0 1 5 -5 h1 a5 5 0 0 1 5 5 V21 a1.5 1.5 0 0 1 -1.5 1.5 h-8 A1.5 1.5 0 0 1 0 21 Z`} />
    </g>
  ))
  return (
    <svg viewBox={`0 0 ${10 * STEP - (STEP - BODY)} 23`} className="h-6 w-auto shrink-0" aria-hidden="true">
      <clipPath id={id}>
        <rect x="0" y="0" width={filled} height="23" />
      </clipPath>
      <g fill={DID_NOT}>{row}</g>
      <g fill={color} clipPath={`url(#${id})`}>{row}</g>
    </svg>
  )
}

/** One group: its name, ten people, and the number in words. */
function Group({ label, value, n, muted }) {
  return (
    <li className={`py-2 sm:flex sm:items-center sm:gap-4 ${muted ? 'mt-1 border-t border-mist pt-3' : ''}`}>
      <span className="block sm:flex-1 min-w-0 mb-1 sm:mb-0">
        <span className={`block text-sm break-words ${muted ? 'text-muted' : 'text-ink'}`}>{label}</span>
        {n ? <span className="block text-xs text-muted">{n.toLocaleString()} customers</span> : null}
      </span>
      <span className="flex items-center gap-3">
        <People value={value} color={muted ? EVERYONE : DID} />
        <span className={`w-24 text-sm tabular-nums whitespace-nowrap ${muted ? 'text-muted' : 'text-ink font-semibold'}`}>
          {inHundred(value)} in 100
        </span>
      </span>
    </li>
  )
}

/** Say this once for each set of charts. */
export function HowToRead({ words, className }) {
  return <p className={className}>Each row is 10 typical customers. The coloured ones {words?.past || 'left'}.</p>
}

/** "Two year" left 15 times as often, in words someone would say out loud. */
export function timesAsOften(high, low) {
  const times = high / low
  if (times < 1.35) return 'a little more often than'
  if (times < 1.75) return 'about one and a half times as often as'
  if (times < 2.5) return 'about twice as often as'
  return `about ${Math.round(times)} times as often as`
}

/**
 * How many in 100, drawn as people. Knowa supplies every number; this only draws them.
 * bars: [{ label, value (0 to 1), n }], reference: { label, value } for everyone together.
 */
export default function PeopleChart({ chart, words, explain = true, className = '' }) {
  return (
    <figure className={className}>
      {(chart.title || chart.subtitle) && (
        <figcaption className="mb-2">
          {chart.title && <span className="block text-sm font-medium text-ink">{chart.title}</span>}
          {chart.subtitle && <span className="block text-xs text-muted mt-0.5">{chart.subtitle}</span>}
        </figcaption>
      )}
      <ul>
        {chart.bars.map((b) => (
          <Group key={b.label} {...b} />
        ))}
        {chart.reference && <Group {...chart.reference} muted />}
      </ul>
      {explain && <HowToRead words={words} className="mt-2 text-xs text-muted" />}
    </figure>
  )
}
