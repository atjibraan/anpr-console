import React, { useEffect, useState } from 'react'
import { api, cropUrl, frameUrl } from '../api.js'
import { useApp } from '../ctx.jsx'
import { stateName, fmtTime, ago, CATEGORIES } from '../utils.js'
import { Badge, WatchBadge, Plate, SevBadge } from './ui.jsx'
import WatchForm from './WatchForm.jsx'

export default function VehicleDrawer() {
  const { vehicle, closeVehicle, tick, refresh, toast, can } = useApp()
  const [v, setV] = useState(null), [err, setErr] = useState(''), [note, setNote] = useState('')
  const [editWatch, setEditWatch] = useState(false), [big, setBig] = useState(null)

  useEffect(() => {
    if (!vehicle) return
    setErr(''); api.vehicle(vehicle).then(setV).catch((e) => setErr(e.message))
  }, [vehicle, tick])
  useEffect(() => { setEditWatch(false); setV(null); setBig(null) }, [vehicle])
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && (big ? setBig(null) : closeVehicle())
    window.addEventListener('keydown', esc); return () => window.removeEventListener('keydown', esc)
  }, [big, closeVehicle])

  if (!vehicle) return null
  const risky = v?.watch?.active && CATEGORIES[v.watch.category]?.risky
  const maxH = v ? Math.max(1, ...v.by_hour) : 1

  async function addNote(e) {
    e.preventDefault(); if (!note.trim()) return
    await api.addNote(vehicle, note); setNote(''); refresh()
  }
  async function removeWatch() {
    if (!confirm(`Remove ${vehicle} from the watchlist?`)) return
    await api.deleteWatch(v.watch.id); toast({ severity: 'info', title: 'Removed from watchlist', text: vehicle }); refresh()
  }

  return (
    <>
      <div className="drawer-bg" onClick={closeVehicle} />
      <aside className={`drawer ${risky ? 'risky' : ''}`}>
        <div className="drawer-head">
          <div>
            <Plate text={vehicle} size="lg" noLink />
            <div className="muted small" style={{ marginTop: 6 }}>{v ? `${stateName(v.state)}${v.valid_format ? '' : ' · non-standard format'}` : 'Loading…'}</div>
          </div>
          <button className="x big" onClick={closeVehicle}>×</button>
        </div>
        {err && <div className="error">{err}</div>}
        {v && (
          <div className="drawer-body">
            {risky && <div className="danger-banner">⚠ {v.watch.category.toUpperCase()} VEHICLE{v.watch.reason && ` — ${v.watch.reason}`}</div>}
            {v.similar.length > 0 && (
              <div className="warn-banner">Only 1 character different from watchlist plate{v.similar.length > 1 ? 's' : ''}: {v.similar.map((s) => <Plate key={s} text={s} size="sm" />)}
                <div className="small">Could be an OCR mistake — compare the plate photos.</div></div>
            )}

            <div className="mini-tiles">
              <div><div className="tile-label">Sightings</div><div className="tile-value sm">{v.count}</div></div>
              <div><div className="tile-label">First seen</div><div className="small strong">{fmtTime(v.first_seen)}</div></div>
              <div><div className="tile-label">Last seen</div><div className="small strong">{fmtTime(v.last_seen)}</div><div className="muted small">{ago(v.last_seen)}</div></div>
            </div>

            <section>
              <div className="row between"><h4>Watchlist</h4>
                {v.watch ? <div className="row gap"><WatchBadge watch={v.watch} />
                  {can('admin') && <><button className="link-btn" onClick={() => setEditWatch((x) => !x)}>edit</button>
                  <button className="link-btn danger-text" onClick={removeWatch}>remove</button></>}</div>
                : can('admin') ? <button className="small-btn" onClick={() => setEditWatch((x) => !x)}>+ Add to watchlist</button> : <span className="muted small">not listed</span>}
              </div>
              {editWatch && <WatchForm plate={vehicle} category={v.watch?.category || 'wanted'} reason={v.watch?.reason || ''} compact onDone={() => setEditWatch(false)} />}
            </section>

            <section>
              <h4>Time of day</h4>
              <div className="hours">
                {v.by_hour.map((n, h) => <div key={h} title={`${h}:00 — ${n}`}><span style={{ height: `${(n / maxH) * 100}%` }} /></div>)}
              </div>
              <div className="row between muted small"><span>00:00</span><span>12:00</span><span>23:00</span></div>
              <div className="muted small" style={{ marginTop: 6 }}>
                Cameras: {Object.entries(v.cameras).map(([k, n]) => `${k === '-' ? 'uploads' : k} (${n})`).join(', ') || '—'}
              </div>
            </section>

            {v.alerts.length > 0 && (
              <section><h4>Alerts ({v.alerts.length})</h4>
                {v.alerts.slice(0, 6).map((a) => <div key={a.id} className="alert-mini"><SevBadge severity={a.severity} /> <span className="small">{a.message}</span> <span className="muted small">· {ago(a.ts)}</span></div>)}
              </section>
            )}

            <section>
              <h4>Notes</h4>
              {can('operator') && <form onSubmit={addNote} className="row gap"><input className="grow" placeholder="e.g. white Swift, usually parks at gate 2" value={note} onChange={(e) => setNote(e.target.value)} /><button>Add</button></form>}
              {v.notes.map((n) => (
                <div key={n.id} className="note"><span>{n.text}</span><span className="muted small">{fmtTime(n.ts)}
                  {can('operator') && <button className="link-btn danger-text" onClick={async () => { await api.deleteNote(n.id); refresh() }}>delete</button>}</span></div>
              ))}
            </section>

            <section>
              <h4>Sighting history</h4>
              {v.sightings.length === 0 && <div className="muted small">Never seen by a camera.</div>}
              <div className="timeline">
                {v.sightings.map((s) => (
                  <div key={s.id} className="tl-item">
                    {can('operator') ? <img src={frameUrl(s.id)} alt="" className="tl-frame" onClick={() => setBig(s.id)} loading="lazy" /> : <span className="crop-hidden tl-frame">🔒</span>}
                    <div className="grow">
                      <div className="row gap wrap">{can('operator') && <img src={cropUrl(s.id)} alt="" className="crop" style={{ height: 30 }} loading="lazy" />}<Badge status={s.status} />{s.distant && <span className="tag">distant</span>}</div>
                      <div className="small">{fmtTime(s.ts)} · {s.camera || s.source}</div>
                      {s.original && s.original !== s.plate && <div className="muted small">corrected from <span className="mono">{s.original}</span></div>}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}
      </aside>
      {big && <div className="lightbox" onClick={() => setBig(null)}><img src={frameUrl(big)} alt="" /></div>}
    </>
  )
}
