import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Copy, Sparkles } from 'lucide-react'
import { useApi, useLoad } from '../../lib/api'
import PeopleChart from './PeopleChart'

/** True when this Knowa can use AI help at all. */
export function useAiHelp() {
  return Boolean(useLoad('/assistant').data?.available)
}

function Note() {
  return (
    <p className="mt-2 text-xs text-muted">
      Written by AI from the facts above. It doesn&apos;t see names or contact details. Check it before
      you use it.
    </p>
  )
}

function Problem({ children }) {
  return <p role="alert" className="mt-3 text-sm text-coral">{children}</p>
}

const CHANNELS = [
  { id: 'email', label: 'Email' },
  { id: 'text', label: 'Text message' },
  { id: 'call', label: 'Call notes' },
]

/** A message the owner edits and sends themselves. Knowa never sends it. */
export function DraftMessage({ projectId, predictionId }) {
  const api = useApi()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)

  const draft = async (channel) => {
    setBusy(channel)
    setError('')
    setCopied(false)
    try {
      const r = await api(`/projects/${projectId}/customers/${predictionId}/draft`, {
        method: 'POST',
        body: { channel },
      })
      setText(r.text)
    } catch (err) {
      setError(err.message)
    }
    setBusy('')
  }

  const copy = async () => {
    await navigator.clipboard.writeText(text)
    setCopied(true)
  }

  return (
    <section className="mt-8" aria-labelledby="draft-heading">
      <h2 id="draft-heading" className="font-display text-lg font-semibold text-ink mb-1">
        What to say
      </h2>
      <p className="text-sm text-muted mb-3">We&apos;ll write a first draft for you to change and send.</p>
      <div className="flex flex-wrap gap-2">
        {CHANNELS.map((c) => (
          <button
            key={c.id}
            type="button"
            className="btn-secondary inline-flex items-center gap-1.5"
            disabled={Boolean(busy)}
            onClick={() => draft(c.id)}
          >
            <Sparkles size={14} /> {busy === c.id ? 'Writing…' : c.label}
          </button>
        ))}
      </div>
      {error && <Problem>{error}</Problem>}
      {text && (
        <div className="mt-4">
          <label htmlFor="draft-text" className="sr-only">Draft message</label>
          <textarea
            id="draft-text"
            rows={Math.min(14, text.split('\n').length + 2)}
            className="input w-full"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <button type="button" className="btn-ghost text-sm mt-2 inline-flex items-center gap-1.5" onClick={copy}>
            <Copy size={14} /> {copied ? 'Copied' : 'Copy'}
          </button>
          <Note />
        </div>
      )}
    </section>
  )
}

const saved = (key) => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null // storage can be blocked; the message still works
  }
}

/** The message for a group. Changes are remembered on this device, for the next list too. */
export function GroupMessage({ group: g, project, run }) {
  const api = useApi()
  const ai = useAiHelp()
  const key = `knowa.message.${project.id}.${g.key}`
  const [text, setText] = useState(() => saved(key) ?? g.message ?? '')
  const [byAi, setByAi] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)
  const blanks = [...new Set(text.match(/\[[^\]\n]+\]/g) || [])]

  const change = (value) => {
    setText(value)
    setCopied(false)
    try {
      if (value === (g.message ?? '')) localStorage.removeItem(key)
      else localStorage.setItem(key, value)
    } catch {
      // not remembered, but still usable now
    }
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      setError('Your browser blocked copying. Select the message and copy it yourself.')
    }
  }

  const rewrite = async () => {
    setBusy(true)
    setError('')
    try {
      const r = await api(`/projects/${project.id}/lists/${run.id}/draft`, {
        method: 'POST',
        body: { group: g.key, channel: 'email' },
      })
      change(r.text)
      setByAi(true)
    } catch (err) {
      setError(err.message)
    }
    setBusy(false)
  }

  const id = `message-${encodeURIComponent(g.key)}`
  return (
    <div className="mt-4 max-w-2xl">
      <label htmlFor={id} className="block text-sm font-medium text-ink mb-1">
        {g.together ? 'Message to send' : 'A way to start'}
      </label>
      <textarea
        id={id}
        rows={Math.min(12, Math.max(4, text.split('\n').length + 2))}
        className="input text-sm"
        placeholder="Write what you'd like to say"
        value={text}
        onChange={(e) => change(e.target.value)}
      />
      {blanks.length > 0 && <p className="mt-1 text-sm text-muted">Fill in before sending: {blanks.join(', ')}</p>}
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className="btn-secondary" disabled={!text.trim()} onClick={copy}>
          <Copy size={14} aria-hidden="true" /> {copied ? 'Copied' : 'Copy message'}
        </button>
        {ai && (
          <button type="button" className="btn-ghost" disabled={busy} onClick={rewrite}>
            <Sparkles size={14} aria-hidden="true" /> {busy ? 'Writing…' : 'Write another with AI'}
          </button>
        )}
        {g.message && text !== g.message && (
          <button
            type="button"
            className="btn-ghost"
            onClick={() => {
              change(g.message)
              setByAi(false)
            }}
          >
            Use the original
          </button>
        )}
      </div>
      {error && <Problem>{error}</Problem>}
      {byAi && <Note />}
      <p className="mt-2 text-xs text-muted">Knowa doesn&apos;t send anything. Paste this into your own email or messages.</p>
    </div>
  )
}

/** Questions about their own customers, answered from Knowa's numbers. */
export function AskQuestion({ projectId, words }) {
  const api = useApi()
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const examples = [
    `Why do customers ${words.present}?`,
    'What should I try first?',
    'Is contacting customers working?',
  ]

  const ask = async (text) => {
    const q = (text ?? question).trim()
    if (q.length < 3) return
    setQuestion(q)
    setBusy(true)
    setError('')
    setAnswer(null)
    try {
      const r = await api(`/projects/${projectId}/ask`, { method: 'POST', body: { question: q } })
      setAnswer({ question: q, text: r.text, charts: r.charts || [], steps: r.steps || [], links: r.links || [] })
    } catch (err) {
      setError(err.message)
    }
    setBusy(false)
  }

  return (
    <section className="mt-12 max-w-2xl" aria-labelledby="ask-heading">
      <h2 id="ask-heading" className="font-display text-xl font-semibold text-ink">
        Ask about your customers
      </h2>
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          ask()
        }}
      >
        <label htmlFor="ask-input" className="sr-only">Your question</label>
        <input
          id="ask-input"
          className="input flex-1"
          maxLength={500}
          placeholder={examples[0]}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button type="submit" className="btn-primary" disabled={busy || question.trim().length < 3}>
          {busy ? 'Thinking…' : 'Ask'}
        </button>
      </form>
      <div className="mt-2 flex flex-wrap gap-2">
        {examples.map((q) => (
          <button
            key={q}
            type="button"
            className="text-xs border border-mist rounded-control px-2.5 py-1 text-muted hover:text-ink"
            disabled={busy}
            onClick={() => ask(q)}
          >
            {q}
          </button>
        ))}
      </div>
      <p role="status" className={busy ? 'mt-4 text-sm text-muted' : 'sr-only'}>
        {busy ? 'Looking through your customers. This can take up to a minute.' : ''}
      </p>
      {error && <Problem>{error}</Problem>}
      {answer && (
        <div className="mt-4 surface p-5 text-sm">
          <p className="text-muted mb-2">{answer.question}</p>
          <div className="text-ink whitespace-pre-wrap leading-relaxed">{answer.text}</div>
          {answer.charts.map((c) => (
            <PeopleChart key={c.id} chart={c} words={words} className="mt-4 border border-mist rounded-control p-4" />
          ))}
          {answer.links.includes('customers') && (
            <Link to={`/customers?project=${projectId}`} className="btn-secondary mt-4 inline-flex">
              See who to contact
            </Link>
          )}
          {answer.steps.length > 0 && (
            <details className="mt-4">
              <summary className="cursor-pointer text-muted hover:text-ink">How Knowa worked this out</summary>
              <ol className="mt-2 list-decimal pl-5 space-y-1 text-muted">
                {answer.steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
            </details>
          )}
          <p className="mt-3 text-xs text-muted">
            Written by AI. Knowa did the counting and checked that every number in the answer came from your data. It
            can still get the meaning wrong, so check anything important.
          </p>
        </div>
      )}
    </section>
  )
}
