import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import { day, useApi, useLoad } from '../../lib/api'

const ROLES = [
  { value: 'member', label: 'Member', hint: 'Can load customers, train models and follow up' },
  { value: 'viewer', label: 'Viewer', hint: 'Can look but not change anything' },
  { value: 'admin', label: 'Admin', hint: 'Can also manage the team and delete projects' },
]

/** Teammates, invite links and access. */
export default function TeamSettings({ canEdit, roleLabel }) {
  const { user } = useAuth()
  const api = useApi()
  const { data, error, loading, reload } = useLoad('/auth/members?include_disabled=true')
  const [email, setEmail] = useState('')
  const [role, setRole] = useState('member')
  const [invite, setInvite] = useState(null)
  const [problem, setProblem] = useState('')
  const [copied, setCopied] = useState(false)

  const send = async (e) => {
    e.preventDefault()
    setProblem('')
    setCopied(false)
    try {
      const made = await api('/auth/invitations', { method: 'POST', body: { email, role } })
      setInvite({ ...made, link: `${window.location.origin}/join#${made.token}` })
      setEmail('')
    } catch (err) {
      setInvite(null)
      setProblem(err.message)
    }
  }

  const resetPassword = async (member) => {
    setProblem('')
    setCopied(false)
    try {
      const made = await api(`/auth/members/${member.id}/password-reset`, { method: 'POST' })
      setInvite({ ...made, link: `${window.location.origin}/reset-password#${made.token}` })
    } catch (err) {
      setInvite(null)
      setProblem(err.message)
    }
  }

  const setActive = async (member, active) => {
    setProblem('')
    try {
      await api(`/auth/members/${member.id}`, { method: 'PATCH', body: { is_active: active } })
      reload()
    } catch (err) {
      setProblem(err.message)
    }
  }

  return (
    <section className="border border-mist" aria-labelledby="team-heading">
      <div className="px-5 py-4 border-b border-mist">
        <h2 id="team-heading" className="font-display text-lg font-semibold text-ink">Team</h2>
      </div>
      <div className="px-5 py-5 space-y-5">
        {loading && !data && <div className="skeleton h-10 w-full" />}
        {error && <p className="text-sm text-coral">{error}</p>}
        <ul className="divide-y divide-mist border border-mist">
          {(data?.members || []).map((m) => (
            <li key={m.id} className="px-4 py-3 flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm text-ink font-medium truncate">
                  {m.name}
                  {m.id === user?.id && <span className="text-muted font-normal"> (you)</span>}
                  {m.is_active === false && <span className="text-coral font-normal"> (no access)</span>}
                </p>
                <p className="text-xs text-muted truncate">{m.email}</p>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs text-muted">{roleLabel(m.role)}</span>
                {canEdit && m.id !== user?.id && m.is_active !== false &&
                  (user?.role === 'owner' || !['owner', 'admin'].includes(m.role)) && (
                  <button type="button" className="text-xs text-teal hover:underline" onClick={() => resetPassword(m)}>
                    Reset password
                  </button>
                )}
                {canEdit && m.id !== user?.id && m.role !== 'owner' && (
                  <button type="button" className="text-xs text-teal hover:underline" onClick={() => setActive(m, m.is_active === false)}>
                    {m.is_active === false ? 'Restore access' : 'Remove access'}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>

        {canEdit && (
          <form onSubmit={send} className="space-y-3">
            <div className="flex flex-wrap items-end gap-3">
              <div className="flex-1 min-w-[12rem]">
                <label htmlFor="invite-email" className="block text-sm font-medium text-ink mb-1">Invite by email address</label>
                <input id="invite-email" type="email" required className="input" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div>
                <label htmlFor="invite-role" className="block text-sm font-medium text-ink mb-1">Role</label>
                <select id="invite-role" className="input" value={role} onChange={(e) => setRole(e.target.value)}>
                  {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                </select>
              </div>
              <button type="submit" className="btn-primary">Create invite link</button>
            </div>
            <p className="text-xs text-muted">{ROLES.find((r) => r.value === role).hint}.</p>
          </form>
        )}
        {problem && <p role="alert" className="text-sm text-coral">{problem}</p>}
        {invite && (
          <div className="border border-teal/40 rounded-control p-4 text-sm" role="status">
            <p className="text-ink">
              Send this link to {invite.email} yourself. It works once, {invite.expires_at ? `until ${day(invite.expires_at)}` : `for ${invite.expires_in_minutes} minutes`}, and won&apos;t be shown again.
            </p>
            <div className="mt-2 flex gap-2">
              <input readOnly aria-label="One-time link" className="input font-mono text-xs" value={invite.link} onFocus={(e) => e.target.select()} />
              <button
                type="button"
                className="btn-secondary shrink-0"
                onClick={() => navigator.clipboard?.writeText(invite.link).then(() => setCopied(true))}
              >
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  )
}
