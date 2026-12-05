// Calls the backend under /api/v1 with relative URLs; the gateway adds the user's token.
// Usage: api.get('/spaces?type=meeting_room'), api.post('/reservations', body), api.del(path, body?).
// api.post(path, body, true) resolves to { status, data }, for routes that answer 200 or 201.
// api.post(path, body, false, { signal, timeout }) can be cancelled or time out.

export class ApiError extends Error {
  constructor(status, code) {
    super(code)
    this.status = status // 0 when the network failed
    this.code = code // the backend's {"detail": "<CODE>"}, else NETWORK or HTTP_<status>
  }
}

// A staff account that also belongs to a company may act as a company user (switch in ui/Shell.jsx).
// The backend ignores the header for any other account.
export const VIEW_KEY = 'optispace.view'
function companyView() {
  try { return localStorage.getItem(VIEW_KEY) === 'company' } catch { return false }
}

// options: signal (an AbortController's, code CANCELLED) and timeout in ms (code TIMEOUT); none by default.
async function request(method, path, body, withStatus = false, { signal, timeout } = {}) {
  const signals = [signal, timeout && AbortSignal.timeout(timeout)].filter(Boolean)
  let res, status, data
  try {
    res = await fetch(`/api/v1${path}`, {
      method,
      redirect: 'manual',
      // Without AbortSignal.any (Safari < 17.4, Firefox < 124) only the caller's signal applies, else the timeout.
      signal: signals.length > 1 && AbortSignal.any ? AbortSignal.any(signals) : signals[0],
      headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(companyView() ? { 'X-OptiSpace-View': 'company' } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    // An expired session gets the gateway's redirect to Keycloak: treated as a 401.
    status = res.type === 'opaqueredirect' ? 401 : res.status
    // An abort can also land while the body is read.
    data = status === 204 ? null : await res.json().catch((e) => { if (['AbortError', 'TimeoutError'].includes(e.name)) throw e; return null })
  } catch (e) {
    throw new ApiError(0, e.name === 'TimeoutError' ? 'TIMEOUT' : e.name === 'AbortError' ? 'CANCELLED' : 'NETWORK')
  }
  if (res.ok) return withStatus ? { status, data } : data
  // App.jsx listens to this to show the expired-session page.
  if (status === 401) window.dispatchEvent(new Event('api:unauthorized'))
  throw new ApiError(status, typeof data?.detail === 'string' ? data.detail : `HTTP_${status}`)
}

export const api = {
  get: (path) => request('GET', path),
  post: (path, body, withStatus, options) => request('POST', path, body, withStatus, options),
  put: (path, body) => request('PUT', path, body),
  patch: (path, body) => request('PATCH', path, body),
  del: (path, body) => request('DELETE', path, body),
}
