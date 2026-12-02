import React, { useEffect, useState } from 'react'
import { api, cameraStreamUrl } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Plate, Empty } from '../components/ui.jsx'
import { ago } from '../utils.js'

const STATUS = {
  online: ['Online', 'ok'], connecting: ['Connecting…', 'info'], reconnecting: ['Reconnecting…', 'warn'], offline: ['Offline', 'bad'],
  stalled: ['No picture', 'warn'], disabled: ['Disabled', 'off'], stopped: ['Stopped', 'off'], starting: ['Starting…', 'info'],
}
const EMPTY = { name: '', url: '', sample_fps: 4, fast: true }

function CameraForm({ initial, onDone, onCancel }) {
  const { toast } = useApp()
  const [f, setF] = useState(initial || EMPTY), [snap, setSnap] = useState(null), [busy, setBusy] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  async function test() {
    setBusy('test'); setSnap(null)
    try { setSnap(await api.testCamera(f.url)) } catch (e) { toast({ severity: 'medium', title: 'Camera test failed', text: e.message }) }
    setBusy('')
  }
  async function save(e) {
    e.preventDefault(); setBusy('save')
    try {
      const body = { ...f, sample_fps: Number(f.sample_fps) }
      initial ? await api.editCamera(initial.id, body) : await api.addCamera(body)
      toast({ severity: 'info', title: initial ? 'Camera updated' : 'Camera added', text: f.name }); onDone()
    } catch (e2) { toast({ severity: 'medium', title: 'Not saved', text: e2.message }) }
    setBusy('')
  }
  return (
    <form className="cam-form" onSubmit={save}>
      <div className="row wrap gap">
        <input placeholder="Name, e.g. Highway cam 1" value={f.name} onChange={set('name')} required style={{ width: 200 }} />
        <input className="mono grow" placeholder="http://192.168.1.5:8080/video   or   rtsp://user:pass@ip:554/stream1   or   0" value={f.url} onChange={set('url')} required />
        <button type="button" onClick={test} disabled={!f.url || !!busy}>{busy === 'test' ? 'Testing…' : 'Test connection'}</button>
      </div>
      <div className="row wrap gap" style={{ marginTop: 8 }}>
        <label className="small">Frames analysed / s
          <select value={f.sample_fps} onChange={set('sample_fps')} style={{ marginLeft: 6 }}>{[1, 2, 3, 4, 6, 8].map((n) => <option key={n}>{n}</option>)}</select></label>
        <label className="row gap small"><input type="checkbox" checked={f.fast} onChange={set('fast')} />Fast mode (pretrained OCR only)</label>
        <button className="primary" disabled={!!busy}>{busy === 'save' ? 'Saving…' : initial ? 'Save' : 'Add camera'}</button>
        {onCancel && <button type="button" className="link-btn" onClick={onCancel}>cancel</button>}
      </div>
      {snap && <div className="snap"><img src={snap.snapshot} alt="" /><div className="ok-text small">✓ Connected — {snap.width}×{snap.height}</div></div>}
    </form>
  )
}

export default function Cameras() {
  const { can, tick, refresh } = useApp()
  const [list, setList] = useState([]), [adding, setAdding] = useState(false), [editing, setEditing] = useState(null), [help, setHelp] = useState(false)
  const [bust, setBust] = useState(Date.now())
  useEffect(() => {
    let alive = true
    const load = () => api.cameras().then((l) => alive && setList(l)).catch(() => {})
    load(); const t = setInterval(load, 2000); return () => { alive = false; clearInterval(t) }
  }, [tick])
  const isAdmin = can('admin')
  const toggle = async (c) => { await api.editCamera(c.id, { enabled: !c.enabled }); setBust(Date.now()); refresh() }
  const remove = async (c) => { if (confirm(`Remove camera "${c.name}"? Its past sightings stay.`)) { await api.deleteCamera(c.id); refresh() } }

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Cameras</h2><div className="muted small">Phones, CCTV and webcams read 24/7 by the server — no browser needed. Each passing vehicle is tracked and logged once.</div></div>
        <div className="row gap">
          <button onClick={() => setHelp((h) => !h)}>{help ? 'Hide' : 'How to connect a camera'}</button>
          {isAdmin && <button className="primary" onClick={() => setAdding((a) => !a)}>+ Add camera</button>}
        </div>
      </div>
      {help && (
        <Card title="Connecting cameras">
          <div className="help-grid small">
            <div><b>Android phone (free)</b><ol><li>Install <b>IP Webcam</b> from Play Store</li><li>Open it → scroll down → <b>Start server</b></li><li>It shows an address like <span className="mono">http://192.168.1.5:8080</span></li><li>Use <span className="mono">http://192.168.1.5:8080/video</span></li></ol></div>
            <div><b>DroidCam (Android / iPhone)</b><ol><li>Install DroidCam, open it</li><li>Note the Wi-Fi IP shown</li><li>Use <span className="mono">http://IP:4747/video</span></li></ol></div>
            <div><b>CCTV / Wi-Fi camera (RTSP)</b><ul>
              <li>Tapo: <span className="mono">rtsp://user:pass@IP:554/stream1</span></li>
              <li>Hikvision: <span className="mono">rtsp://user:pass@IP:554/Streaming/Channels/101</span></li>
              <li>CP Plus / Dahua: <span className="mono">rtsp://user:pass@IP:554/cam/realmonitor?channel=1&subtype=0</span></li></ul></div>
            <div><b>USB / laptop webcam</b><ul><li>Enter <span className="mono">0</span> for the first webcam, <span className="mono">1</span> for the second…</li></ul>
              <div className="muted">Phones and cameras must be on the <b>same Wi-Fi</b> as this PC. Passwords in URLs are stored encrypted.</div></div>
          </div>
        </Card>
      )}
      {adding && isAdmin && <Card title="Add camera"><CameraForm onDone={() => { setAdding(false); refresh() }} onCancel={() => setAdding(false)} /></Card>}
      {list.length === 0 && !adding && <Card><Empty icon="📷" title="No cameras yet">{isAdmin ? 'Click “+ Add camera”. Two phones with IP Webcam are enough for a demo.' : 'Ask an admin to add cameras.'}</Empty></Card>}
      <div className="cam-grid">
        {list.map((c) => {
          const h = c.health, [label, tone] = STATUS[h.status] || [h.status, 'info']
          return (
            <Card key={c.id} className="cam-card">
              <div className="row between">
                <div><b>{c.name}</b>{isAdmin && <div className="muted xs mono">{c.url}</div>}</div>
                <span className={`cstat cstat-${tone}`}>● {label}</span>
              </div>
              {editing === c.id ? <CameraForm initial={{ ...c, sample_fps: c.sample_fps }} onDone={() => { setEditing(null); setBust(Date.now()); refresh() }} onCancel={() => setEditing(null)} /> : (
                <div className="cam-view">
                  {c.enabled && h.status !== 'disabled'
                    ? <img src={cameraStreamUrl(c.id, bust)} alt="" onError={(e) => { e.currentTarget.style.opacity = 0.2 }} onLoad={(e) => { e.currentTarget.style.opacity = 1 }} />
                    : <div className="cam-off">Camera disabled</div>}
                  {h.error && <div className="cam-err">{h.error}</div>}
                </div>
              )}
              <div className="cam-stats">
                <div><span className="muted xs">Camera fps</span><b>{h.fps_in ?? '—'}</b></div>
                <div><span className="muted xs">Read / s</span><b>{h.fps_processed ?? '—'}</b></div>
                <div><span className="muted xs">ms / frame</span><b>{h.ms_per_frame ?? '—'}</b></div>
                <div><span className="muted xs">Today</span><b>{h.vehicles_today}</b></div>
              </div>
              <div className="row between small">
                <span>{h.last_vehicle ? <>Last: <Plate text={h.last_vehicle.plate} size="sm" /> <span className="muted">{ago(h.last_vehicle.ts)}</span></> : <span className="muted">No vehicle yet</span>}</span>
                {h.reconnects > 0 && <span className="muted xs">{h.reconnects} reconnect(s)</span>}
              </div>
              {isAdmin && (
                <div className="row gap cam-actions">
                  <label className="switch" title={c.enabled ? 'Disable' : 'Enable'}><input type="checkbox" checked={c.enabled} onChange={() => toggle(c)} /><span /></label>
                  <span className="small">{c.enabled ? 'Running' : 'Off'}</span>
                  <button className="link-btn" onClick={() => setEditing(editing === c.id ? null : c.id)}>edit</button>
                  <button className="link-btn danger-text" onClick={() => remove(c)}>remove</button>
                </div>
              )}
            </Card>
          )
        })}
      </div>
    </div>
  )
}
