import React, { useRef, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { fileToDataURL } from '../utils.js'
import ImageWithBoxes from '../components/ImageWithBoxes.jsx'
import { Badge, Plate, WatchBadge, Card } from '../components/ui.jsx'
import WatchForm from '../components/WatchForm.jsx'

const ENGINE = { yolo_chars: 'Your model', global_ocr: 'Pretrained OCR', video_vote: 'Video vote' }

export default function Detect() {
  const { refresh, can } = useApp()
  const [items, setItems] = useState([])            // [{name, src, res}]
  const [cur, setCur] = useState(0), [sel, setSel] = useState(null)
  const [busy, setBusy] = useState(null), [err, setErr] = useState(''), [drag, setDrag] = useState(false)
  const [camera, setCamera] = useState('')
  const [watchFor, setWatchFor] = useState(null)
  const input = useRef()

  async function handle(files) {
    const list = [...files].filter((f) => f.type.startsWith('image/')); if (!list.length) return
    setErr('')
    for (let i = 0; i < list.length; i++) {
      setBusy(`${i + 1} / ${list.length}`)
      try {
        const src = await fileToDataURL(list[i])
        const res = await api.detect(list[i], { filename: list[i].name, camera })
        setItems((x) => { const n = [{ name: list[i].name, src, res }, ...x]; return n })
        setCur(0); setSel(null)
      } catch (e) { setErr(`${list[i].name}: ${e.message}`) }
    }
    setBusy(null); refresh()
  }

  const it = items[cur]
  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Detect from photos</h2><div className="muted small">Every plate found is saved to history and checked against the watchlist.</div></div>
        <input placeholder="Location label (optional), e.g. Gate 1" value={camera} onChange={(e) => setCamera(e.target.value)} style={{ width: 260 }} />
      </div>
      <div className={`dropzone ${drag ? 'drag' : ''}`} onClick={() => input.current.click()}
           onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
           onDrop={(e) => { e.preventDefault(); setDrag(false); handle(e.dataTransfer.files) }}>
        <input ref={input} type="file" accept="image/*" multiple hidden onChange={(e) => handle(e.target.files)} />
        {busy ? <><div className="spinner" /> Reading plates… {busy}</> : <><b>Drop car photos here</b>&nbsp;or click to choose — several at once is fine</>}
      </div>
      {err && <div className="error">{err}</div>}

      {it && (
        <>
          {it.res.alerts.filter((a) => a.severity !== 'info').map((a) => (
            <div key={a.id} className={a.severity === 'high' ? 'danger-banner' : 'warn-banner'}>⚠ {a.message}</div>
          ))}
          <div className="grid-3-2">
            <Card title={it.name} right={<span className="muted small">{it.res.count} plate(s) · {(it.res.time_ms / 1000).toFixed(1)} s</span>}>
              <ImageWithBoxes src={it.src} width={it.res.width} height={it.res.height} plates={it.res.plates} selected={sel} onSelect={setSel} />
            </Card>
            <div className="stack">
              {it.res.count === 0 && <Card><div className="muted">No plates found in this image.</div></Card>}
              {it.res.plates.map((p, i) => (
                <div key={i} className={`card plate-card ${sel === i ? 'active' : ''}`} onClick={() => setSel(i)}>
                  <div className="row between wrap gap">
                    <div className="row gap"><Plate text={p.plate} /><WatchBadge watch={p.watch} /></div>
                    <div className="row gap">{p.distant && <span className="tag">distant</span>}<Badge status={p.status} /></div>
                  </div>
                  <table className="table compact">
                    <thead><tr><th>Reader</th><th>Read</th><th>Conf.</th><th>Format</th></tr></thead>
                    <tbody>{p.readings.map((r) => (
                      <tr key={r.engine} className={r.engine === p.engine ? 'winner' : ''}>
                        <td>{ENGINE[r.engine] || r.engine}{r.engine === p.engine && ' ★'}</td>
                        <td className="mono">{r.raw || <span className="muted">— nothing —</span>}</td>
                        <td>{Math.round(r.confidence * 100)}%</td><td>{r.valid_format ? '✓' : '✗'}</td>
                      </tr>))}</tbody>
                  </table>
                  {can('admin') && <div className="row gap" style={{ marginTop: 8 }}>
                    <button className="small-btn" onClick={(e) => { e.stopPropagation(); setWatchFor(watchFor === i ? null : i) }}>{p.watch ? 'Edit watchlist' : '+ Watchlist'}</button>
                  </div>}
                  {watchFor === i && <div onClick={(e) => e.stopPropagation()}><WatchForm plate={p.plate} category={p.watch?.category || 'wanted'} reason={p.watch?.reason || ''} compact onDone={() => setWatchFor(null)} /></div>}
                </div>
              ))}
            </div>
          </div>
          {items.length > 1 && (
            <div className="thumbs">{items.map((x, i) => <img key={i} src={x.src} className={i === cur ? 'active' : ''} title={x.name} onClick={() => { setCur(i); setSel(null) }} />)}</div>
          )}
        </>
      )}
    </div>
  )
}
