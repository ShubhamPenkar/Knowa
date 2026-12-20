import { useState } from 'react'
import { Link } from 'react-router-dom'
import { request } from '../lib/api'

function Page({ title, error, children }) {
  return (
    <main className="min-h-screen flex items-center justify-center bg-paper px-6">
      <div className="w-full max-w-sm">
        <h1 className="page-title text-2xl">{title}</h1>
        {error && <p role="alert" className="mt-4 text-sm text-coral">{error}</p>}
        {children}
        <p className="mt-8 text-sm">
          <Link to="/login" className="text-teal hover:underline">Back to sign in</Link>
        </p>
      </div>
    </main>
  )
}

/** Ask for a reset link. */
export function ForgotPassword() {
  const [email, setEmail] = useState('')
  const [reply, setReply] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      setReply(await request(null, '/auth/password-reset/request', { method: 'POST', body: { email } }))
    } catch (err) {
      setError(err.message)
    }
    setBusy(false)
  }

  if (reply) {
    return (
      <Page title={reply.email_enabled ? 'Check your email' : 'Ask your admin'}>
        <p role="status" className="mt-4 text-sm text-muted">
          {reply.email_enabled
            ? `If ${email} has an account, a reset link is on its way.`
            : "This workspace can't send email. Your workspace owner or admin can make you a reset link in Settings, under Team."}
        </p>
      </Page>
    )
  }
  return (
    <Page title="Forgot your password?" error={error}>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <div>
          <label htmlFor="forgot-email" className="block text-sm font-medium text-ink mb-1">Email</label>
          <input id="forgot-email" type="email" required autoComplete="email" className="input" value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <button type="submit" className="btn-primary w-full" disabled={busy}>{busy ? 'Sending…' : 'Get a reset link'}</button>
      </form>
    </Page>
  )
}

/** Choose a new password. The token sits after the # so it never reaches server logs. */
export function ResetPassword() {
  const token = window.location.hash.slice(1)
  const [password, setPassword] = useState('')
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await request(null, '/auth/password-reset/confirm', { method: 'POST', body: { token, password } })
      localStorage.removeItem('token')
      setDone(true)
    } catch (err) {
      setError(err.message)
    }
    setBusy(false)
  }

  if (done) {
    return (
      <Page title="Password changed">
        <p role="status" className="mt-4 text-sm text-muted">You&apos;ve been signed out everywhere. Sign in with your new password.</p>
      </Page>
    )
  }
  return (
    <Page title="Choose a new password" error={error}>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <div>
          <label htmlFor="new-password" className="block text-sm font-medium text-ink mb-1">New password</label>
          <input id="new-password" type="password" required minLength={8} autoComplete="new-password" className="input" value={password} onChange={(e) => setPassword(e.target.value)} />
          <p className="mt-1 text-xs text-muted">At least 8 characters.</p>
        </div>
        <button type="submit" className="btn-primary w-full" disabled={busy}>{busy ? 'Saving…' : 'Save password'}</button>
      </form>
    </Page>
  )
}
