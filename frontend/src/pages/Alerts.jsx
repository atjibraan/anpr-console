import React, { useEffect, useState } from 'react'
import { api, cropUrl } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Plate, SevBadge, Empty } from '../components/ui.jsx'
import { fmtTime, ago } from '../utils.js'

const KIND = { exact: 'Watchlist match', possible: 'Possible match (1 char off)', frequent: 'Frequent vehicle', speed: 'Over-speed' }

export default function Alerts() {
  const { tick, refresh, setUnack, sound, setSound, can } = useApp()
  const [items, setItems] = useState([]), [open, setOpen] = useState(true), [sev, setSev] = useState('')
  useEffect(() => { api.alerts({ unack_only: open, limit: 300 }).then((r) => { setItems(r.items); setUnack(r.unacknowledged) }) }, [tick, open])
  const shown = items.filter((a) => !sev || a.severity === sev)
  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Alerts</h2><div className="muted small">Raised when a watchlist plate (or a near-miss) is seen, or a vehicle appears unusually often.</div></div>
        <div className="row gap">
          <label className="row gap small"><input type="checkbox" checked={sound} onChange={(e) => setSound(e.target.checked)} />Sound</label>
          {can('operator') && <button onClick={async () => { await api.ackAll(); refresh() }} disabled={!items.some((a) => !a.acknowledged)}>Acknowledge all</button>}
        </div>
      </div>
      <Card>
        <div className="filters">
          <div className="seg"><button className={open ? 'on' : ''} onClick={() => setOpen(true)}>Open</button><button className={!open ? 'on' : ''} onClick={() => setOpen(false)}>All</button></div>
          <div className="seg">{['', 'high', 'medium', 'low'].map((s) => <button key={s} className={sev === s ? 'on' : ''} onClick={() => setSev(s)}>{s || 'any severity'}</button>)}</div>
        </div>
        {shown.length === 0 ? <Empty icon="🛡" title={open ? 'No open alerts' : 'No alerts'} /> : shown.map((a) => (
          <div key={a.id} className={`alert-row sev-border-${a.severity} ${a.acknowledged ? 'dim' : ''}`}>
            {a.sighting_id && <img src={cropUrl(a.sighting_id)} className="crop" style={{ height: 44 }} alt="" />}
            <div className="grow">
              <div className="row gap wrap"><SevBadge severity={a.severity} /><b>{KIND[a.kind] || a.kind}</b>{a.plate && <Plate text={a.plate} size="sm" />}</div>
              <div className="small">{a.message}</div>
              <div className="muted small">{fmtTime(a.ts)} ({ago(a.ts)}) · {a.camera || a.source || '—'}</div>
            </div>
            {!a.acknowledged ? (can('operator') && <button onClick={async () => { await api.ack(a.id); refresh() }}>Acknowledge</button>) : <span className="muted small">acknowledged</span>}
          </div>
        ))}
      </Card>
    </div>
  )
}
