export const STATE_NAMES = {
  AN:'Andaman & Nicobar', AP:'Andhra Pradesh', AR:'Arunachal Pradesh', AS:'Assam', BR:'Bihar', CH:'Chandigarh',
  CG:'Chhattisgarh', DD:'Daman & Diu', DL:'Delhi', DN:'Dadra & Nagar Haveli', GA:'Goa', GJ:'Gujarat',
  HP:'Himachal Pradesh', HR:'Haryana', JH:'Jharkhand', JK:'Jammu & Kashmir', KA:'Karnataka', KL:'Kerala',
  LA:'Ladakh', LD:'Lakshadweep', MH:'Maharashtra', ML:'Meghalaya', MN:'Manipur', MP:'Madhya Pradesh',
  MZ:'Mizoram', NL:'Nagaland', OD:'Odisha', OR:'Odisha', PB:'Punjab', PY:'Puducherry', RJ:'Rajasthan',
  SK:'Sikkim', TN:'Tamil Nadu', TR:'Tripura', TS:'Telangana', UK:'Uttarakhand', UP:'Uttar Pradesh', WB:'West Bengal',
  BH:'Bharat series',
}
export const stateName = (c) => STATE_NAMES[c] || 'Unknown'

export const CATEGORIES = {
  stolen:    { label: 'Stolen',    color: '#dc2626', risky: true },
  wanted:    { label: 'Wanted',    color: '#ea580c', risky: true },
  blacklist: { label: 'Blacklist', color: '#a16207', risky: true },
  vip:       { label: 'VIP',       color: '#7c3aed', risky: false },
  staff:     { label: 'Staff',     color: '#0d9488', risky: false },
}

export const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString() : '—')
export const fmtShort = (t) => (t ? new Date(t * 1000).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')
export function ago(t) {
  if (!t) return '—'
  const s = Math.max(0, Date.now() / 1000 - t)
  if (s < 60) return `${Math.round(s)}s ago`
  if (s < 3600) return `${Math.round(s / 60)}m ago`
  if (s < 86400) return `${Math.round(s / 3600)}h ago`
  return `${Math.round(s / 86400)}d ago`
}

export const normPlate = (t) => (t || '').toUpperCase().replace(/[^A-Z0-9]/g, '')
export const VALID = /^([A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2})$/

export function fileToDataURL(file) {
  return new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = bad; r.readAsDataURL(file) })
}
export function download(filename, text, type = 'text/plain') {
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type }))
  a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
export function toCSV(rows) {
  if (!rows.length) return ''
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const keys = Object.keys(rows[0])
  return [keys.join(','), ...rows.map((r) => keys.map((k) => esc(r[k])).join(','))].join('\n')
}

/** short alarm beep (no audio files needed) */
export function beep(severity = 'high') {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    const tones = severity === 'high' ? [880, 660, 880] : [660]
    tones.forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain()
      o.frequency.value = f; o.type = 'square'; g.gain.value = 0.06
      o.connect(g); g.connect(ctx.destination)
      o.start(ctx.currentTime + i * 0.18); o.stop(ctx.currentTime + i * 0.18 + 0.14)
    })
  } catch {}
}
