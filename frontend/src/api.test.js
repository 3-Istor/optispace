import assert from 'node:assert/strict'
import { api } from './api.js'

const originalFetch = globalThis.fetch
try {
  const stalled = (_path, { signal }) => new Promise((_resolve, reject) => {
    if (signal.aborted) reject(new Error('aborted'))
    signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true })
  })
  globalThis.fetch = stalled
  await assert.rejects(api.get('/slow', { timeoutMs: 5 }), (error) => error.code === 'TIMEOUT')
  const controller = new AbortController()
  const pending = api.post('/report', undefined, false, { signal: controller.signal, timeoutMs: 1000 })
  controller.abort()
  await assert.rejects(pending, (error) => error.code === 'CANCELLED')
  globalThis.fetch = async (_path, { signal }) => ({ status: 200, ok: true, json: () => new Promise((_resolve, reject) => {
    signal.addEventListener('abort', () => reject(new Error('body aborted')), { once: true })
  }) })
  await assert.rejects(api.get('/slow-body', { timeoutMs: 5 }), (error) => error.code === 'TIMEOUT')
  globalThis.fetch = async () => ({ status: 429, ok: false, json: async () => ({ detail: 'GENERATION_LIMIT_REACHED' }) })
  await assert.rejects(api.post('/report'), (error) => error.status === 429 && error.code === 'GENERATION_LIMIT_REACHED')
  globalThis.fetch = async () => ({ status: 200, ok: true, json: async () => ({ report_id: 'kept' }) })
  assert.deepEqual(await api.get('/kept'), { report_id: 'kept' })
  console.log('API: timeout, cancellation, explicit quota and successful response OK')
} finally { globalThis.fetch = originalFetch }
