import React, { useEffect, useMemo, useRef, useState } from 'react'
import { api, uploadVideo } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Badge, Plate, Crop, WatchBadge, Empty } from '../components/ui.jsx'
import { CATEGORIES, download, toCSV } from '../utils.js'

const fmtT = (s) => { s = Math.max(0, s || 0); const m = Math.floor(s / 60); return `${m}:${String(Math.floor(s % 60)).padStart(2, '0')}` }
const STATUS_LABEL = { queued: 'Queued', processing: 'Processing', done: 'Done', error: 'Failed', cancelled: 'Cancelled' }
const isRisky = (w) => w && w.active && CATEGORIES[w.category]?.risky
const colorOf = (v) => (isRisky(v.watch) ? '#dc2626' : v.watch?.active ? (CATEGORIES[v.watch.category]?.color || '#7c3aed') : v.status === 'OK' ? '#16a34a' : '#f59e0b')

export default function Videos() {
  const { refresh, toast } = useApp()
  const [jobs, setJobs] = useState([])
  const [sel, setSel] = useState(null)                 // selected job id
  const [detail, setDetail] = useState(null)           // job with detections
  const [localUrls, setLocalUrls] = useState({})       // job id -> object URL of the uploaded file (this session only)
  const [opts, setOpts] = useState({ sample_fps: 3, fast: true, camera: '', recorded: '' })
  const [upload, setUpload] = useState(null)           // {name, p}
  const [drag, setDrag] = useState(false), [err, setErr] = useState('')
  const input = useRef()

  // poll the job list while something is running
  useEffect(() => {
    let alive = true, t
    const load = async () => {
      try {
        const list = await api.videos(); if (!alive) return
        setJobs(list)
        const running = list.some((j) => j.status === 'processing' || j.status === 'queued')
        t = setTimeout(load, running ? 1500 : 6000)
      } catch { t = setTimeout(load, 5000) }
    }
    load(); return () => { alive = false; clearTimeout(t) }
  }, [])

  // keep the selected job's detail (with detections) fresh
  const selJob = jobs.find((j) => j.id === sel)
  useEffect(() => {
    if (!sel) return setDetail(null)
    api.video(sel, true).then(setDetail).catch(() => {})
  }, [sel, selJob?.done_samples, selJob?.status])

  // when a job finishes, refresh the rest of the app (new sightings / alerts)
  const prevStatus = useRef({})
  useEffect(() => {
    jobs.forEach((j) => {
      const before = prevStatus.current[j.id]
      if (before && before !== j.status && j.status === 'done') {
        toast({ severity: j.alert_count ? 'high' : 'info', title: `Video processed: ${j.name}`, text: `${j.vehicle_count} vehicle(s)${j.alert_count ? `, ${j.alert_count} alert(s)` : ''}` })
        refresh()
      }
      prevStatus.current[j.id] = j.status
    })
  }, [jobs])

  async function handle(files) {
    const f = [...files].find((x) => x.type.startsWith('video/') || /\.(mp4|mov|avi|mkv|webm|m4v)$/i.test(x.name))
    if (!f) return setErr('Please choose a video file (MP4, WebM, MOV, AVI, MKV).')
    setErr(''); setUpload({ name: f.name, p: 0 })
    try {
      const recorded_at = opts.recorded ? new Date(opts.recorded).getTime() / 1000 : 0
      const job = await uploadVideo(f, { ...opts, recorded_at }, (p) => setUpload({ name: f.name, p }))
      setLocalUrls((u) => ({ ...u, [job.id]: URL.createObjectURL(f) }))
      setJobs((j) => [job, ...j]); setSel(job.id)
    } catch (e) { setErr(e.message) }
    setUpload(null)
  }

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Video files</h2><div className="muted small">Upload recorded footage. Each vehicle is tracked across frames and its plate is decided by voting over many reads.</div></div>
      </div>

      <Card>
        <div className="row wrap gap" style={{ marginBottom: 12 }}>
          <label className="small muted">Frames analysed per second
            <select value={opts.sample_fps} onChange={(e) => setOpts({ ...opts, sample_fps: Number(e.target.value) })} style={{ marginLeft: 6 }}>
              {[1, 2, 3, 5, 8].map((n) => <option key={n} value={n}>{n}{n === 3 ? ' (recommended)' : ''}</option>)}
            </select>
          </label>
          <label className="small muted">Reading mode
            <select value={opts.fast ? 'fast' : 'accurate'} onChange={(e) => setOpts({ ...opts, fast: e.target.value === 'fast' })} style={{ marginLeft: 6 }}>
              <option value="fast">Fast — pretrained OCR</option><option value="accurate">Accurate — both readers (slower)</option>
            </select>
          </label>
          <input placeholder="Camera / location label (optional)" value={opts.camera} onChange={(e) => setOpts({ ...opts, camera: e.target.value })} style={{ width: 240 }} />
          <label className="small muted" title="Needed for section speed between two recorded clips">Recording started at
            <input type="datetime-local" step="1" value={opts.recorded} onChange={(e) => setOpts({ ...opts, recorded: e.target.value })} style={{ marginLeft: 6 }} /></label>
        </div>
        <div className={`dropzone ${drag ? 'drag' : ''}`} onClick={() => !upload && input.current.click()}
             onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
             onDrop={(e) => { e.preventDefault(); setDrag(false); !upload && handle(e.dataTransfer.files) }}>
          <input ref={input} type="file" accept="video/*,.mkv,.avi,.mov" hidden onChange={(e) => { handle(e.target.files); e.target.value = '' }} />
          {upload ? <div className="upload-prog"><div className="row between small"><span>Uploading {upload.name}</span><b>{Math.round(upload.p * 100)}%</b></div>
                      <div className="pbar"><div style={{ width: `${upload.p * 100}%` }} /></div></div>
                  : <><b>Drop a video here</b>&nbsp;or click to choose — MP4, WebM, MOV, AVI</>}
        </div>
        <div className="muted xs" style={{ marginTop: 8 }}>The uploaded video is deleted from the server right after processing; only the detected vehicles are kept.</div>
        {err && <div className="error" style={{ marginTop: 10 }}>{err}</div>}
      </Card>

      {jobs.length > 0 && (
        <Card title="Processed videos">
          <table className="table">
            <thead><tr><th>Video</th><th>Status</th><th>Progress</th><th>Vehicles</th><th>Alerts</th><th>Length</th><th></th></tr></thead>
            <tbody>{jobs.map((j) => (
              <tr key={j.id} className={`clickable-row ${sel === j.id ? 'sel' : ''}`} onClick={() => setSel(j.id)}>
                <td className="strong">{j.name}<div className="muted xs">{j.camera}</div></td>
                <td><span className={`jstat jstat-${j.status}`}>{STATUS_LABEL[j.status]}</span>{j.error && <div className="xs danger-text">{j.error}</div>}</td>
                <td style={{ minWidth: 160 }}>
                  <div className="pbar"><div style={{ width: `${j.progress * 100}%` }} /></div>
                  <div className="muted xs">{Math.round(j.progress * 100)}%{j.status === 'processing' && j.eta > 0 && ` · ~${fmtT(j.eta)} left`}{j.status === 'done' && ` · took ${fmtT(j.elapsed)}`}</div>
                </td>
                <td className="strong">{j.vehicle_count}</td>
                <td>{j.alert_count ? <span className="sev sev-high">{j.alert_count}</span> : <span className="muted">0</span>}</td>
                <td>{j.duration ? fmtT(j.duration) : '—'}</td>
                <td>{(j.status === 'processing' || j.status === 'queued') && <button className="small-btn danger" onClick={(e) => { e.stopPropagation(); api.cancelVideo(j.id) }}>Cancel</button>}</td>
              </tr>))}</tbody>
          </table>
        </Card>
      )}

      {detail && <JobView job={detail} src={localUrls[detail.id]} />}
    </div>
  )
}

function JobView({ job, src }) {
  const videoRef = useRef()
  const [now, setNow] = useState(0)
  const [boxes, setBoxes] = useState([])
  const dets = job.detections || []
  const byTrack = useMemo(() => Object.fromEntries(job.vehicles.map((v) => [v.track, v])), [job.vehicles])
  const window_ = 1 / job.sample_fps + 0.08

  // sync boxes to playback
  useEffect(() => {
    let raf
    const tick = () => {
      const v = videoRef.current
      if (v) {
        const t = v.currentTime; setNow(t)
        let lo = 0, hi = dets.length - 1, k = -1
        while (lo <= hi) { const m = (lo + hi) >> 1; if (dets[m].t <= t) { k = m; lo = m + 1 } else hi = m - 1 }
        setBoxes(k >= 0 && t - dets[k].t <= window_ ? dets[k].plates : [])
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick); return () => cancelAnimationFrame(raf)
  }, [dets, window_])

  const seek = (t) => { const v = videoRef.current; if (v) { v.currentTime = Math.max(0, t - 0.2); v.play().catch(() => {}) } }
  const active = new Set(boxes.map((b) => b.track))
  const dur = job.duration || (dets.length ? dets[dets.length - 1].t : 1)

  function exportCSV() {
    download(`${job.name}_vehicles.csv`, toCSV(job.vehicles.map((v) => ({
      plate: v.plate, status: v.status, appears_at: fmtT(v.first_t), leaves_at: fmtT(v.last_t), reads: v.reads,
      agreement: v.agreement, watchlist: v.watch ? v.watch.category : '', alternatives: v.alternatives.map((a) => `${a.text} (${Math.round(a.share * 100)}%)`).join(' | '),
    }))), 'text/csv')
  }

  return (
    <>
      {job.vehicles.filter((v) => isRisky(v.watch)).map((v) => (
        <div key={v.track} className="danger-banner clickable" onClick={() => seek(v.first_t)}>⚠ {v.watch.category.toUpperCase()} vehicle {v.plate} at {fmtT(v.first_t)} — click to jump</div>
      ))}
      <div className="grid-3-2">
        <Card title={job.name} right={<span className="muted small">{job.width}×{job.height} · {job.fps?.toFixed(0)} fps · {fmtT(job.duration)}</span>}>
          {src ? (
            <>
              <div className="imgbox">
                <video ref={videoRef} src={src} controls playsInline style={{ width: '100%', display: 'block' }} />
                {job.width > 0 && (
                  <svg viewBox={`0 0 ${job.width} ${job.height}`} preserveAspectRatio="none" style={{ pointerEvents: 'none' }}>
                    {boxes.map((b, i) => {
                      const v = byTrack[b.track] || { plate: b.text, status: b.status }
                      const color = colorOf(v), [x1, y1, x2, y2] = b.box, fs = Math.max(14, job.width / 55)
                      const label = v.plate + (isRisky(v.watch) ? ` ⚠ ${v.watch.category.toUpperCase()}` : '')
                      const ly = y1 - fs * 1.4 > 0 ? y1 - fs * 1.4 : y2 + 4
                      return <g key={i}>
                        <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1} fill="none" stroke={color} strokeWidth={Math.max(3, job.width / 300)} rx="3" />
                        <rect x={x1} y={ly} width={label.length * fs * 0.62 + fs * 0.6} height={fs * 1.35} fill={color} rx="3" />
                        <text x={x1 + fs * 0.3} y={ly + fs * 1.02} fill="#fff" fontSize={fs} fontWeight="700" fontFamily="ui-monospace, Menlo, Consolas, monospace">{label}</text>
                      </g>
                    })}
                  </svg>
                )}
              </div>
              <div className="vtimeline" title="Each bar is a vehicle — click to jump">
                {job.vehicles.map((v) => (
                  <div key={v.track} className="vt-seg" onClick={() => seek(v.first_t)} title={`${v.plate} ${fmtT(v.first_t)}–${fmtT(v.last_t)}`}
                       style={{ left: `${(v.first_t / dur) * 100}%`, width: `${Math.max(0.8, ((v.last_t - v.first_t) / dur) * 100)}%`, background: colorOf(v) }} />
                ))}
                <div className="vt-head" style={{ left: `${(now / dur) * 100}%` }} />
              </div>
            </>
          ) : (
            <Empty icon="🎞" title="Video preview not available">The video is only kept in your browser for the session it was uploaded in. Results are below.</Empty>
          )}
          {job.status === 'processing' && <div className="muted small" style={{ marginTop: 8 }}>Still processing — {Math.round(job.progress * 100)}%. Results appear as vehicles leave the frame.</div>}
        </Card>

        <Card title={`Vehicles (${job.vehicles.length})`} right={<button className="small-btn" onClick={exportCSV} disabled={!job.vehicles.length}>Export CSV</button>}>
          {job.vehicles.length === 0 && <Empty icon="🚗" title={job.status === 'done' ? 'No plates found' : 'Waiting for vehicles…'} />}
          <div className="log">
            {job.vehicles.map((v) => (
              <div key={v.track} className={`vrow ${active.has(v.track) ? 'playing' : ''} ${isRisky(v.watch) ? 'risky-row' : ''}`} onClick={() => seek(v.first_t)}>
                <Crop id={v.sighting_id} h={34} />
                <div className="grow">
                  <div className="row gap wrap"><Plate text={v.plate} size="sm" /><WatchBadge watch={v.watch} small /><Badge status={v.status} /></div>
                  <div className="muted xs">{fmtT(v.first_t)}–{fmtT(v.last_t)} · {v.reads} reads · {Math.round(v.agreement * 100)}% agree</div>
                  {v.alternatives.length > 1 && <div className="xs muted">also read: {v.alternatives.slice(1).map((a) => `${a.text} (${Math.round(a.share * 100)}%)`).join(', ')}</div>}
                </div>
                <span className="jump">▶ {fmtT(v.first_t)}</span>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </>
  )
}
