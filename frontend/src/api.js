// Calls the backend under /api/v1 with relative URLs; the gateway adds the user's token.
// Usage: api.get('/spaces?type=meeting_room'), api.post('/reservations', body), api.del(path, body?).
// api.post(path, body, true) resolves to { status, data }, for routes that answer 200 or 201.

export class ApiError extends Error {
  constructor(status, code) {
    super(code)
    this.status = status // 0 when the network failed
    this.code = code // the backend's {"detail": "<CODE>"}, else NETWORK or HTTP_<status>
  }
}

async function request(method, path, body, withStatus = false, options = {}) {
  const controller = new AbortController()
  let timedOut = false
  const cancel = () => controller.abort()
  options.signal?.addEventListener('abort', cancel, { once: true })
  if (options.signal?.aborted) cancel()
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, options.timeoutMs ?? 30000)
  try {
    const res = await fetch(`/api/v1${path}`, {
      method,
      redirect: 'manual',
      signal: controller.signal,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    // An expired session gets the gateway's redirect to Keycloak: treated as a 401.
    const status = res.type === 'opaqueredirect' ? 401 : res.status
    const data = status === 204 ? null : await res.json().catch((failure) => {
      if (controller.signal.aborted) throw failure
      return null
    })
    if (res.ok) return withStatus ? { status, data } : data
    // App.jsx listens to this to show the expired-session page.
    if (status === 401) window.dispatchEvent(new Event('api:unauthorized'))
    throw new ApiError(status, typeof data?.detail === 'string' ? data.detail : `HTTP_${status}`)
  } catch (failure) {
    if (failure instanceof ApiError) throw failure
    throw new ApiError(0, timedOut ? 'TIMEOUT' : options.signal?.aborted ? 'CANCELLED' : 'NETWORK')
  } finally {
    clearTimeout(timer)
    options.signal?.removeEventListener('abort', cancel)
  }
}

export const api = {
  get: (path, options) => request('GET', path, undefined, false, options),
  post: (path, body, withStatus, options) => request('POST', path, body, withStatus, options),
  patch: (path, body) => request('PATCH', path, body),
  del: (path, body) => request('DELETE', path, body),
}
