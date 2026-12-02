import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Badge, Plate, Crop, WatchBadge, Empty } from '../components/ui.jsx'
import { STATE_NAMES, stateName, fmtShort, download, toCSV } from '../utils.js'

const PRESETS = [['', 'Any time'], [3600, 'Last hour'], [86400, 'Last 24 h'], [604800, 'Last 7 days']]
const PAGE = 50

export default function Search() {
  const { tick } = useApp()
  const [f, setF] = useState({ q: '', status: '', source: '', state: '', camera: '', range: '' })
  const [data, setData] = useState({ total: 0, items: [] }), [limit, setLimit] = useState(PAGE), [busy, setBusy] = useState(false)
  const set = (k) => (e) => { setF({ ...f, [k]: e.target.value }); setLimit(PAGE) }

  useEffect(() => {
    const t = setTimeout(() => {
      setBusy(true)
      api.sightings({ q: f.q, status: f.status, source: f.source, state: f.state, camera: f.camera,
                      since: f.range ? Date.now() / 1000 - Number(f.range) : '', limit })
        .then(setData).catch(() => {}).finally(() => setBusy(false))
    }, 250)
    return () => clearTimeout(t)
  }, [f, limit, tick])

  function exportCSV() {
    download(`sightings_${Date.now()}.csv`, toCSV(data.items.map((s) => ({
      time: new Date(s.ts * 1000).toLocaleString(), plate: s.plate, state: stateName(s.state), status: s.status,
      watchlist: s.watch ? s.watch.category : '', camera: s.camera || '', source: s.source, confidence: s.confidence,
    }))), 'text/csv')
  }

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Search sightings</h2><div className="muted small">Type part of a plate (e.g. "14BX") — click any plate to see its full history.</div></div>
        <button onClick={exportCSV} disabled={!data.items.length}>Export CSV</button>
      </div>
      <Card>
        <div className="filters">
          <input className="mono grow" placeholder="Plate contains…" value={f.q} onChange={set('q')} autoFocus />
          <select value={f.range} onChange={set('range')}>{PRESETS.map(([v, l]) => <option key={l} value={v}>{l}</option>)}</select>
          <select value={f.status} onChange={set('status')}><option value="">Any status</option><option>OK</option><option>CHECK</option><option>REVIEWED</option></select>
          <select value={f.source} onChange={set('source')}><option value="">Any source</option><option value="upload">Uploads</option><option value="live">Live camera</option><option value="video">Video files</option><option value="camera">Cameras</option></select>
          <select value={f.state} onChange={set('state')}><option value="">Any state</option>
            {Object.entries(STATE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <input placeholder="Camera" value={f.camera} onChange={set('camera')} style={{ width: 130 }} />
        </div>
        <div className="muted small" style={{ margin: '10px 0' }}>{busy ? 'Searching…' : `${data.total} sighting(s)`}</div>
        {data.items.length === 0 && !busy ? <Empty icon="🔎" title="No sightings match" /> : (
          <table className="table">
            <thead><tr><th></th><th>Plate</th><th>State</th><th>Status</th><th>Watchlist</th><th>Camera</th><th>Time</th></tr></thead>
            <tbody>{data.items.map((s) => (
              <tr key={s.id}>
                <td><Crop id={s.id} /></td><td><Plate text={s.plate} size="sm" /></td><td>{stateName(s.state)}</td>
                <td><Badge status={s.status} /></td><td><WatchBadge watch={s.watch} small /></td>
                <td>{s.camera || s.source}</td><td className="small">{fmtShort(s.ts)}</td>
              </tr>))}</tbody>
          </table>
        )}
        {data.total > data.items.length && <button style={{ marginTop: 12 }} onClick={() => setLimit(limit + PAGE)}>Load more ({data.total - data.items.length} left)</button>}
      </Card>
    </div>
  )
}
