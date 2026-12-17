const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

export function getApiBase() {
  return API_BASE
}

export async function apiFetch(path, options = {}) {
  const token = localStorage.getItem('cca_token')
  const headers = {
    ...(options.headers || {}),
  }
  if (token && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    credentials: 'include',
  })

  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`
    try {
      const data = await resp.json()
      if (data?.detail) detail = data.detail
    } catch {
      // ignore non-JSON error body
    }
    const err = new Error(detail)
    err.status = resp.status
    throw err
  }

  const contentType = resp.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    return resp.json()
  }
  return resp
}
