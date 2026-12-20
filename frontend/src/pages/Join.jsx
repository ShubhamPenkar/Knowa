import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { request } from '../lib/api'

/** Accept an invite. The token sits after the # so it never reaches server logs. */
export default function Join() {
  const token = window.location.hash.slice(1)
  const [invite, setInvite] = useState(null)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    request(null, '/auth/invitations/lookup', { method: 'POST', body: { token } })
      .then(setInvite)
      .catch((e) => setError(e.message))
  }, [token])

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const session = await request(null, '/auth/invitations/accept', {
        method: 'POST',
        body: { token, name, password },
      })
      localStorage.setItem('token', session.access_token)
      window.location.replace('/')
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-paper px-6">
      <div className="w-full max-w-sm">
        <h1 className="page-title text-2xl">
          {invite ? `Join ${invite.organization}` : 'Join your team'}
        </h1>
        {error && <p role="alert" className="mt-4 text-sm text-coral">{error}</p>}
        {!invite && error && (
          <p className="mt-2 text-sm text-muted">
            Ask your teammate for a new link, or <Link to="/login" className="text-teal hover:underline">sign in</Link>.
          </p>
        )}
        {invite && (
          <form onSubmit={submit} className="mt-6 space-y-4">
            <p className="text-sm text-muted">You&apos;re joining as {invite.email}.</p>
            <div>
              <label htmlFor="join-name" className="block text-sm font-medium text-ink mb-1">Your name</label>
              <input id="join-name" className="input" required autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <label htmlFor="join-password" className="block text-sm font-medium text-ink mb-1">Password</label>
              <input id="join-password" type="password" className="input" required minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
              <p className="mt-1 text-xs text-muted">At least 8 characters.</p>
            </div>
            <button type="submit" className="btn-primary w-full" disabled={busy}>
              {busy ? 'Joining…' : 'Join'}
            </button>
          </form>
        )}
      </div>
    </main>
  )
}
