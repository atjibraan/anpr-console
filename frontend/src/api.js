const ENV_URL = import.meta.env.VITE_API_URL
// - VITE_API_URL set      -> use it
// - Vite dev server :5173 -> backend on :8000
// - served by the backend (desktop app / production) -> same origin
export const API_URL = (ENV_URL || (location.port === '5173' ? 'http://localhost:8000' : location.origin)).replace(/\/$/, '')

// the login cookie must travel with every request (credentials: 'include')
async function req(path, opts = {}) {
  const r = await fetch(`${API_URL}${path}`, { credentials: 'include', ...opts })
  if (r.status === 401 && !path.startsWith('/auth/')) window.dispatchEvent(new Event('anpr:logged-out'))
  if (!r.ok) {
    let msg = `API error ${r.status}`
    try { const j = await r.json(); if (j.detail) msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch {}
    throw new Error(msg)
  }
  return r.headers.get('content-type')?.includes('json') ? r.json() : r
}
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== '' && v != null && v !== false)).toString()

export const api = {
  health: () => req('/health'),
  detect: (blob, { fast = false, source = 'upload', camera = '', filename = 'image.jpg' } = {}) => {
    const fd = new FormData(); fd.append('file', blob, filename)
    return req(`/detect?${qs({ fast, source, camera })}`, { method: 'POST', body: fd })
  },
  sightings: (params) => req(`/sightings?${qs(params)}`),
  review: (id, text) => req(`/sightings/${id}/review`, json('POST', { text })),
  deleteSighting: (id) => req(`/sightings/${id}`, { method: 'DELETE' }),
  exportTraining: () => req('/export/training'),
  vehicle: (plate) => req(`/vehicles/${encodeURIComponent(plate)}`),
  addNote: (plate, text) => req(`/vehicles/${encodeURIComponent(plate)}/notes`, json('POST', { text })),
  deleteNote: (id) => req(`/notes/${id}`, { method: 'DELETE' }),
  watchlist: () => req('/watchlist'),
  addWatch: (item) => req('/watchlist', json('POST', item)),
  addWatchBulk: (items) => req('/watchlist/bulk', json('POST', { items })),
  patchWatch: (id, patch) => req(`/watchlist/${id}`, json('PATCH', patch)),
  deleteWatch: (id) => req(`/watchlist/${id}`, { method: 'DELETE' }),
  alerts: (params = {}) => req(`/alerts?${qs(params)}`),
  ack: (id) => req(`/alerts/${id}/ack`, { method: 'POST' }),
  ackAll: () => req('/alerts/ack-all', { method: 'POST' }),
  videos: () => req('/videos'),
  video: (id, detections = false) => req(`/videos/${id}?detections=${detections}`),
  cancelVideo: (id) => req(`/videos/${id}/cancel`, { method: 'POST' }),
  authState: () => req('/auth/state'),
  setup: (username, password) => req('/auth/setup', json('POST', { username, password })),
  login: (username, password) => req('/auth/login', json('POST', { username, password })),
  logout: () => req('/auth/logout', { method: 'POST' }),
  changePassword: (old_password, new_password) => req('/auth/password', json('POST', { old_password, new_password })),
  users: () => req('/users'),
  addUser: (u) => req('/users', json('POST', u)),
  editUser: (id, patch) => req(`/users/${id}`, json('PATCH', patch)),
  deleteUser: (id) => req(`/users/${id}`, { method: 'DELETE' }),
  audit: (params) => req(`/audit?${qs(params)}`),
  telegram: () => req('/settings/telegram'),
  saveTelegram: (cfg) => req('/settings/telegram', json('PUT', cfg)),
  telegramCheck: (token) => req('/settings/telegram/check', json('POST', { token })),
  telegramChats: (token) => req('/settings/telegram/chats', json('POST', { token })),
  telegramTest: () => req('/settings/telegram/test', { method: 'POST' }),
  ask: (question, use_llm = true) => req('/ask', json('POST', { question, use_llm })),
  askStatus: () => req('/ask/status'),
  cameras: () => req('/cameras'),
  addCamera: (c) => req('/cameras', json('POST', c)),
  editCamera: (id, patch) => req(`/cameras/${id}`, json('PATCH', patch)),
  deleteCamera: (id) => req(`/cameras/${id}`, { method: 'DELETE' }),
  testCamera: (url) => req('/cameras/test', json('POST', { url })),
  segments: (since = 0) => req(`/segments?since=${since}`),
  addSegment: (s) => req('/segments', json('POST', s)),
  editSegment: (id, s) => req(`/segments/${id}`, json('PUT', s)),
  deleteSegment: (id) => req(`/segments/${id}`, { method: 'DELETE' }),
  speed: (params = {}) => req(`/speed?${qs(params)}`),
  version: () => req('/version'),
  updateStatus: () => req('/updates/status'),
  updateCheck: () => req('/updates/check', { method: 'POST' }),
  updateInstall: () => req('/updates/install', { method: 'POST' }),
  updateSettings: (s) => req('/updates/settings', json('PUT', s)),
  stats: (hours) => req(`/stats?hours=${hours}&tz_offset=${new Date().getTimezoneOffset()}`),
}

export const cropUrl = (id) => `${API_URL}/sightings/${id}/crop`
export const frameUrl = (id) => `${API_URL}/sightings/${id}/frame`

/** Upload a video with progress callback (fetch can't report upload progress). */
export function uploadVideo(file, { sample_fps = 3, fast = true, camera = '', recorded_at = 0 } = {}, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.withCredentials = true
    xhr.open('POST', `${API_URL}/videos?${qs({ sample_fps, fast, camera, recorded_at })}`)
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total)
    xhr.onload = () => {
      let body = {}; try { body = JSON.parse(xhr.responseText) } catch {}
      xhr.status < 300 ? resolve(body) : reject(new Error(body.detail || `Upload failed (${xhr.status})`))
    }
    xhr.onerror = () => reject(new Error('Upload failed — is the API running?'))
    const fd = new FormData(); fd.append('file', file, file.name); xhr.send(fd)
  })
}

export const cameraStreamUrl = (id, bust = '') => `${API_URL}/cameras/${id}/stream${bust ? `?b=${bust}` : ''}`
