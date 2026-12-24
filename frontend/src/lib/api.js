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
  const { data, loading, error, reload } = useLoad('/projects')
  const projects = (data || []).filter((p) => p.status === 'ready' || p.status === 'trained')
  const [picked, setPicked] = useState(
    () => new URLSearchParams(window.location.search).get('project') || getLastProjectId()
  )
  const project = projects.find((p) => p.id === picked) || projects[0] || null
  const pick = (id) => {
    setLastProjectId(id)
    setPicked(id)
  }
  return { projects, project, pick, loading, error, reload }
}

/** Files owners can upload. */
export const TABLE_FILES = '.xlsx,.xlsm,.csv'
export const withoutExtension = (name) => name.replace(/\.(csv|xls[xm]?)$/i, '')

/** Their name if the file had one, otherwise their ID. */
export const callThem = (c) => c.entity_name || c.entity_id || 'Customer'
/** The ID to show beside a name, when it adds anything. */
export const idBeside = (c) => (c.entity_name && c.entity_name !== c.entity_id ? c.entity_id : null)

export const percent = (v, digits = 0) => (v == null ? '—' : `${(v * 100).toFixed(digits)}%`)
/** 0.265 becomes 27, for sentences like "27 in every 100". */
export const inHundred = (v) => (v > 0 && v < 0.005 ? 'fewer than 1' : Math.round(v * 100))
export const money = (v, currency) => {
  if (v == null) return '—'
  const options = { maximumFractionDigits: 0 }
  if (currency) Object.assign(options, { style: 'currency', currency })
  return Number(v).toLocaleString(undefined, options)
}
/** "23 Oct 2026", never 10/23/2026, which reads differently in different countries. */
export const day = (iso) =>
  new Date(/Z$|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`).toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
