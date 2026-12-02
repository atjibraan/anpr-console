import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import ImageWithBoxes from '../components/ImageWithBoxes.jsx'
import { Badge, Plate, WatchBadge, Card, Empty } from '../components/ui.jsx'
import { CATEGORIES } from '../utils.js'

export default function Live() {
  const { refresh } = useApp()
  const videoRef = useRef(), canvasRef = useRef(), running = useRef(false)
  const [devices, setDevices] = useState([]), [deviceId, setDeviceId] = useState('')
  const [on, setOn] = useState(false), [fast, setFast] = useState(true), [camera, setCamera] = useState('Camera 1')
  const [plates, setPlates] = useState([]), [dims, setDims] = useState([0, 0])
  const [log, setLog] = useState([]), [stats, setStats] = useState({ frames: 0, ms: 0, fps: 0 }), [err, setErr] = useState('')
  const [flash, setFlash] = useState(false)

  useEffect(() => {
    navigator.mediaDevices?.enumerateDevices?.().then((d) => setDevices(d.filter((x) => x.kind === 'videoinput')))
    return () => stop()
  }, [])

  async function start() {
    setErr('')
    if (!navigator.mediaDevices?.getUserMedia) return setErr('Camera not available. Open the app on http://localhost (or https) in Chrome/Edge.')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: false,
        video: deviceId ? { deviceId: { exact: deviceId }, width: { ideal: 1280 } } : { facingMode: 'environment', width: { ideal: 1280 } } })
      videoRef.current.srcObject = stream; await videoRef.current.play()
      navigator.mediaDevices.enumerateDevices().then((d) => setDevices(d.filter((x) => x.kind === 'videoinput')))
      running.current = true; setOn(true); loop()
    } catch (e) { setErr(`Could not open camera: ${e.message}`) }
  }
  function stop() {
    running.current = false; setOn(false); setPlates([])
    const s = videoRef.current?.srcObject; if (s) { s.getTracks().forEach((t) => t.stop()); videoRef.current.srcObject = null }
  }
  async function loop() {
    while (running.current) {
      const v = videoRef.current
      if (!v?.videoWidth) { await new Promise((r) => setTimeout(r, 200)); continue }
      const c = canvasRef.current; c.width = v.videoWidth; c.height = v.videoHeight
      c.getContext('2d').drawImage(v, 0, 0); setDims([c.width, c.height])
      const blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', 0.85))
      try {
        const t = performance.now()
        const res = await api.detect(blob, { fast, source: 'live', camera, filename: 'frame.jpg' })
        if (!running.current) break
        const ms = performance.now() - t
        setPlates(res.plates)
        setStats((s) => ({ frames: s.frames + 1, ms: Math.round(ms), fps: (1000 / ms).toFixed(1) }))
        const fresh = res.plates.filter((p) => !p.duplicate && p.sighting_id)
        if (fresh.length) { setLog((l) => [...fresh.map((p) => ({ ...p, ts: Date.now() / 1000 })), ...l].slice(0, 60)); refresh() }
        if (res.alerts.some((a) => a.severity === 'high')) { setFlash(true); setTimeout(() => setFlash(false), 2500) }
      } catch (e) { setErr(`${e.message}. Is the API running?`); await new Promise((r) => setTimeout(r, 1500)) }
    }
  }

  const risky = log.filter((p) => p.watch?.active && CATEGORIES[p.watch.category]?.risky).length
  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Live camera</h2><div className="muted small">Reads plates continuously. The same plate is logged once per 30 s per camera.</div></div>
      </div>
      <Card>
        <div className="row wrap gap">
          <input value={camera} onChange={(e) => setCamera(e.target.value)} placeholder="Camera / location name" disabled={on} style={{ width: 200 }} />
          <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)} disabled={on}>
            <option value="">Default camera</option>
            {devices.map((d, i) => <option key={d.deviceId || i} value={d.deviceId}>{d.label || `Camera ${i + 1}`}</option>)}
          </select>
          <label className="row gap small"><input type="checkbox" checked={fast} onChange={(e) => setFast(e.target.checked)} disabled={on} />Fast mode</label>
          {!on ? <button className="primary" onClick={start}>▶ Start</button> : <button className="danger" onClick={stop}>■ Stop</button>}
          {on && <span className="live-dot">● LIVE</span>}
          {on && <span className="muted small">{stats.frames} frames · {stats.ms} ms/frame · {stats.fps} fps</span>}
        </div>
      </Card>
      {err && <div className="error">{err}</div>}
      <div className="grid-3-2">
        <Card className={flash ? 'flash' : ''}>
          <div className="video-wrap">
            <ImageWithBoxes width={on ? dims[0] : 0} height={dims[1]} plates={plates}>
              <video ref={videoRef} muted playsInline />
            </ImageWithBoxes>
            {!on && <div className="video-placeholder">Camera is off — press Start</div>}
          </div>
          <canvas ref={canvasRef} hidden />
        </Card>
        <Card title={`Vehicles logged (${log.length})`} right={risky > 0 && <span className="sev sev-high">{risky} watchlist</span>}>
          {log.length === 0 && <Empty icon="🎥" title="Nothing logged yet">Point the camera at a plate (a photo on your phone works too).</Empty>}
          <div className="log">
            {log.map((p, i) => (
              <div key={i} className={`feed-row ${p.watch?.active && CATEGORIES[p.watch.category]?.risky ? 'risky-row' : ''}`}>
                <div className="grow"><Plate text={p.plate} size="sm" /> <WatchBadge watch={p.watch} small />
                  <div className="muted small">{new Date(p.ts * 1000).toLocaleTimeString()}</div></div>
                <Badge status={p.status} />
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  )
}
