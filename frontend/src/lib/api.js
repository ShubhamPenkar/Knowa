import { useCallback, useEffect, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { getLastProjectId, setLastProjectId } from './lastProject'

export function errorText(detail, fallback = 'Something went wrong') {
  if (!detail) return fallback
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
  return detail.message || fallback
}

/** Call the API as the signed-in user. Objects are sent as JSON, FormData as a file upload. */
export async function request(token, path, { method = 'GET', body } = {}) {
  const isForm = body instanceof FormData
  const res = await fetch(`/api${path}`, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body && !isForm ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body && !isForm ? JSON.stringify(body) : body,
  })
  const data = await res.json().catch(() => null)
  if (!res.ok) throw new Error(errorText(data?.detail, `Request failed (${res.status})`))
  return data
}

export function useApi() {
  const { token } = useAuth()
  return useCallback((path, options) => request(token, path, options), [token])
}

/** Load a path and reload on demand. Pass null to load nothing. */
export function useLoad(path) {
  const api = useApi()
  const [state, setState] = useState({ data: null, error: '', loading: Boolean(path) })
  const [version, setVersion] = useState(0)

  useEffect(() => {
    if (!path) {
      setState({ data: null, error: '', loading: false })
      return undefined
    }
    let cancelled = false
    setState((s) => ({ ...s, loading: true }))
    api(path)
      .then((data) => !cancelled && setState({ data, error: '', loading: false }))
      .catch((e) => !cancelled && setState({ data: null, error: e.message, loading: false }))
    return () => {
      cancelled = true
    }
  }, [api, path, version])

  const reload = useCallback(() => setVersion((v) => v + 1), [])
  return { ...state, reload }
}

/** Ready projects and the one being looked at, remembered between pages. */
export function useReadyProject() {
  const { data, loading, error } = useLoad('/projects')
  const projects = (data || []).filter((p) => p.status === 'ready' || p.status === 'trained')
  const [picked, setPicked] = useState(
    () => new URLSearchParams(window.location.search).get('project') || getLastProjectId()
  )
  const project = projects.find((p) => p.id === picked) || projects[0] || null
  const pick = (id) => {
    setLastProjectId(id)
    setPicked(id)
  }
  return { projects, project, pick, loading, error }
}

/** Column names from the first line of a CSV, without uploading it. */
export async function csvColumns(file) {
  const text = await file.slice(0, 65536).text()
  const line = text.replace(/^\uFEFF/, '').split(/\r?\n/, 1)[0]
  const cells = line.match(/("([^"]|"")*"|[^,]*)(,|$)/g) || []
  return cells
    .map((c) => c.replace(/,$/, '').replace(/^"|"$/g, '').replace(/""/g, '"').trim())
    .filter(Boolean)
}

export const percent = (v, digits = 0) => (v == null ? '—' : `${(v * 100).toFixed(digits)}%`)
export const money = (v) =>
  v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })
export const day = (iso) => new Date(`${iso}Z`).toLocaleDateString()
