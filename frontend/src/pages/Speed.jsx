import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Plate, Empty, Crop } from '../components/ui.jsx'
import { BarSeries } from '../components/charts.jsx'
import { fmtShort, download, toCSV } from '../utils.js'

const EMPTY = { name: '', cam_a: '', cam_b: '', distance_km: 1, limit_kmh: 80, both_directions: false, enabled: true }
const dur = (s) => (s >= 60 ? `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, '0')}s` : `${s.toFixed(1)}s`)
const RANGES = [[0, 'All time'], [3600, 'Last hour'], [86400, 'Last 24 h'], [604800, 'Last 7 days']]

function SegmentForm({ cameras, initial, onDone, onCancel }) {
  const { toast } = useApp()
  const [f, setF] = useState(initial || EMPTY)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  async function save(e) {
    e.preventDefault()
    const body = { ...f, distance_km: Number(f.distance_km), limit_kmh: Number(f.limit_kmh) }
    try { initial ? await api.editSegment(initial.id, body) : await api.addSegment(body); toast({ severity: 'info', title: 'Section saved', text: f.name }); onDone() }
    catch (e2) { toast({ severity: 'medium', title: 'Not saved', text: e2.message }) }
  }
  return (
    <form className="seg-form" onSubmit={save}>
      <datalist id="camnames">{cameras.map((c) => <option key={c} value={c} />)}</datalist>
      <input placeholder="Section name, e.g. Pune–Mumbai km 12–14" value={f.name} onChange={set('name')} required style={{ width: 260 }} />
      <label className="small">From camera<input list="camnames" value={f.cam_a} onChange={set('cam_a')} required placeholder="Highway cam 1" /></label>
      <span className="arrow">→</span>
      <label className="small">To camera<input list="camnames" value={f.cam_b} onChange={set('cam_b')} required placeholder="Highway cam 2" /></label>
      <label className="small">Distance (km)<input type="number" step="0.01" min="0.01" value={f.distance_km} onChange={set('distance_km')} required style={{ width: 100 }} /></label>
      <label className="small">Limit (km/h)<input type="number" min="5" max="200" value={f.limit_kmh} onChange={set('limit_kmh')} required style={{ width: 90 }} /></label>
      <label className="row gap small"><input type="checkbox" checked={f.both_directions} onChange={set('both_directions')} />both directions</label>
      <button className="primary">{initial ? 'Save' : 'Add section'}</button>
      {onCancel && <button type="button" className="link-btn" onClick={onCancel}>cancel</button>}
    </form>
  )
}

export default function Speed() {
  const { can, tick, refresh } = useApp()
  const [data, setData] = useState({ segments: [], cameras: [] }), [events, setEvents] = useState([])
  const [range, setRange] = useState(0), [overOnly, setOverOnly] = useState(false), [segId, setSegId] = useState(0)
  const [adding, setAdding] = useState(false), [editing, setEditing] = useState(null)
  useEffect(() => {
    let alive = true
    const since = range ? Date.now() / 1000 - range : 0
    const load = () => Promise.all([api.segments(since), api.speed({ segment_id: segId, over_only: overOnly, since, limit: 300 })])
      .then(([s, e]) => { if (alive) { setData(s); setEvents(e) } }).catch(() => {})
    load(); const t = setInterval(load, 4000); return () => { alive = false; clearInterval(t) }
  }, [tick, range, overOnly, segId])
  const isAdmin = can('admin')

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Section speed</h2><div className="muted small">Average speed between two cameras = distance ÷ travel time. Over the limit → alert (and Telegram).</div></div>
        <div className="row gap">
          <div className="seg">{RANGES.map(([v, l]) => <button key={l} className={range === v ? 'on' : ''} onClick={() => setRange(v)}>{l}</button>)}</div>
          {isAdmin && <button className="primary" onClick={() => setAdding((a) => !a)}>+ Add section</button>}
        </div>
      </div>
      {adding && isAdmin && <Card title="New section"><SegmentForm cameras={data.cameras} onDone={() => { setAdding(false); refresh() }} onCancel={() => setAdding(false)} />
        <div className="muted xs" style={{ marginTop: 8 }}>Use the exact camera names from the Cameras page (or the camera label you gave a video / live camera). Demo tip: with phones 5 m apart, enter 0.1 km — moving a printed plate between them in 5 s then reads as 72 km/h.</div></Card>}

      {data.segments.length === 0 && !adding && <Card><Empty icon="🛣" title="No sections yet">{isAdmin ? 'Add a section between two cameras to start measuring speed.' : 'Ask an admin to set up a section.'}</Empty></Card>}
      {data.segments.map((s) => (
        <Card key={s.id} className="segment-card">
          {editing === s.id ? <SegmentForm cameras={data.cameras} initial={s} onDone={() => { setEditing(null); refresh() }} onCancel={() => setEditing(null)} /> : (
            <div className="row between wrap gap">
              <div>
                <div className="strong">{s.name} {!s.enabled && <span className="tag">off</span>}</div>
                <div className="muted small">{s.cam_a} {s.both_directions ? '⇄' : '→'} {s.cam_b} · {s.distance_km} km · limit <b>{s.limit_kmh} km/h</b></div>
              </div>
              {isAdmin && <div className="row gap"><button className="link-btn" onClick={() => setEditing(s.id)}>edit</button>
                <button className="link-btn danger-text" onClick={async () => { if (confirm(`Delete section ${s.name}?`)) { await api.deleteSegment(s.id); refresh() } }}>delete</button></div>}
            </div>
          )}
          <div className="seg-body">
            <div className="tiles small-tiles4">
              <div className="tile"><div className="tile-label">Vehicles timed</div><div className="tile-value">{s.vehicles}</div></div>
              <div className={`tile ${s.over ? 'danger' : ''}`}><div className="tile-label">Over limit</div><div className="tile-value">{s.over}</div><div className="tile-sub">{s.vehicles ? Math.round((s.over / s.vehicles) * 100) : 0}%</div></div>
              <div className="tile"><div className="tile-label">Average</div><div className="tile-value">{s.avg_kmh ?? '—'}</div><div className="tile-sub">km/h</div></div>
              <div className="tile"><div className="tile-label">85th percentile</div><div className="tile-value">{s.p85_kmh ?? '—'}</div><div className="tile-sub">max {s.max_kmh ?? '—'} km/h</div></div>
            </div>
            {s.vehicles > 0 && <div className="hist"><div className="muted xs">Speed distribution (km/h)</div>
              <BarSeries values={s.histogram} labels={s.histogram.map((_, i) => `${i * 20}–${i * 20 + 19}`)} height={90} color="#0d9488" /></div>}
          </div>
        </Card>
      ))}

      <Card title="Timed vehicles" right={<div className="row gap">
        <select value={segId} onChange={(e) => setSegId(Number(e.target.value))}><option value={0}>All sections</option>{data.segments.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <label className="row gap small"><input type="checkbox" checked={overOnly} onChange={(e) => setOverOnly(e.target.checked)} />over limit only</label>
        <button className="small-btn" disabled={!events.length} onClick={() => download(`speed_${Date.now()}.csv`, toCSV(events.map((e) => ({ plate: e.plate, section: e.segment, from: e.from_cam, to: e.to_cam, entered: new Date(e.ts_a * 1000).toLocaleString(), left: new Date(e.ts_b * 1000).toLocaleString(), seconds: e.seconds, km: e.distance_km, kmh: e.speed_kmh, limit: e.limit_kmh, over: e.over }))), 'text/csv')}>Export CSV</button>
      </div>}>
        {events.length === 0 ? <Empty icon="⏱" title="No timed vehicles yet">A vehicle is timed when it's seen at the first camera and then the second.</Empty> : (
          <table className="table">
            <thead><tr><th></th><th>Plate</th><th>Section</th><th>Entered → left</th><th>Travel time</th><th>Speed</th><th>Limit</th></tr></thead>
            <tbody>{events.map((e) => (
              <tr key={e.id} className={e.over ? 'risky-row' : ''}>
                <td><Crop id={e.sighting_b} h={30} /></td>
                <td><Plate text={e.plate} size="sm" /></td>
                <td className="small">{e.segment}<div className="muted xs">{e.from_cam} → {e.to_cam}</div></td>
                <td className="small">{fmtShort(e.ts_a)} → {new Date(e.ts_b * 1000).toLocaleTimeString()}</td>
                <td>{dur(e.seconds)}</td>
                <td><span className={`speed ${e.over ? 'over' : 'ok'}`}>{Math.round(e.speed_kmh)} km/h</span></td>
                <td className="muted">{e.limit_kmh}</td>
              </tr>))}</tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
