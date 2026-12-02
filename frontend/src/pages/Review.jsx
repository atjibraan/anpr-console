import React, { useEffect, useState } from 'react'
import { api, cropUrl, frameUrl } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Plate, Empty, WatchBadge } from '../components/ui.jsx'
import { VALID, normPlate, fmtTime, download, toCSV } from '../utils.js'

const ENGINE = { yolo_chars: 'Your model', global_ocr: 'Pretrained OCR', video_vote: 'Video vote' }

function Item({ s, onDone }) {
  const { toast } = useApp()
  const [text, setText] = useState(s.plate), [busy, setBusy] = useState(false), [showFrame, setShowFrame] = useState(false)
  const clean = normPlate(text)
  async function confirm() {
    setBusy(true)
    try {
      const r = await api.review(s.id, clean)
      if (r.alerts?.length) toast({ severity: r.alerts[0].severity, title: 'Watchlist match after correction', text: r.alerts[0].message, plate: r.plate })
      onDone(s.id)
    } catch (e) { toast({ severity: 'medium', title: 'Could not save', text: e.message }) }
    setBusy(false)
  }
  return (
    <div className="card review-item">
      <div className="review-imgs">
        <img src={cropUrl(s.id)} alt="" className="review-crop" />
        <button className="link-btn small" onClick={() => setShowFrame((x) => !x)}>{showFrame ? 'hide' : 'show'} full photo</button>
        {showFrame && <img src={frameUrl(s.id)} alt="" className="review-frame" />}
      </div>
      <div className="grow">
        <div className="muted small">{fmtTime(s.ts)} · {s.camera || s.source} {s.distant && '· distant'} <WatchBadge watch={s.watch} small /></div>
        <div className="row wrap gap" style={{ margin: '8px 0' }}>
          {s.readings.filter((r) => r.raw).map((r) => (
            <button key={r.engine} className={`chip ${normPlate(r.cleaned) === clean ? 'on' : ''}`} onClick={() => setText(r.cleaned)}>
              {ENGINE[r.engine] || r.engine}: <span className="mono">{r.cleaned}</span> · {Math.round(r.confidence * 100)}%
            </button>))}
        </div>
        <div className="row gap">
          <input className="mono plate-input" value={text} onChange={(e) => setText(e.target.value.toUpperCase())}
                 onKeyDown={(e) => e.key === 'Enter' && clean.length >= 4 && confirm()} />
          <button className="primary" disabled={busy || clean.length < 4} onClick={confirm}>✓ Confirm</button>
        </div>
        <div className={`small ${VALID.test(clean) ? 'ok-text' : 'warn-text'}`}>{VALID.test(clean) ? '✓ valid Indian plate format' : '⚠ non-standard format (allowed — some plates are special)'}</div>
      </div>
    </div>
  )
}

export default function Review() {
  const { tick, refresh, toast, can } = useApp()
  const [queue, setQueue] = useState([]), [done, setDone] = useState([]), [loading, setLoading] = useState(true)
  useEffect(() => {
    Promise.all([api.sightings({ status: 'CHECK', limit: 100 }), api.sightings({ status: 'REVIEWED', limit: 200 })])
      .then(([q, d]) => { setQueue(q.items); setDone(d.items) }).finally(() => setLoading(false))
  }, [tick])

  async function exportTraining() {
    const data = await api.exportTraining()
    download(`anpr_training_${Date.now()}.json`, JSON.stringify(data, null, 2), 'application/json')
    toast({ severity: 'info', title: 'Exported', text: `${data.length} corrected plates` })
  }
  const corrected = done.filter((s) => s.original && s.original !== s.plate).length

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Review queue</h2><div className="muted small">Plates where the readers disagreed or weren't sure. Your corrections become training data.</div></div>
        <div className="row gap">
          <button onClick={() => download(`reviewed_${Date.now()}.csv`, toCSV(done.map((s) => ({ time: fmtTime(s.ts), correct: s.plate, model_said: s.original || '', camera: s.camera || s.source }))), 'text/csv')} disabled={!done.length}>Export CSV</button>
          {can('admin') && <button className="primary" onClick={exportTraining} disabled={!done.length}>Export training data ({done.length})</button>}
        </div>
      </div>
      <div className="tiles small-tiles">
        <div className="tile warn"><div className="tile-label">Waiting</div><div className="tile-value">{queue.length}</div></div>
        <div className="tile info"><div className="tile-label">Reviewed</div><div className="tile-value">{done.length}</div></div>
        <div className="tile"><div className="tile-label">Corrected</div><div className="tile-value">{corrected}</div><div className="tile-sub">model was wrong</div></div>
      </div>
      {loading ? <div className="muted">Loading…</div> : queue.length === 0 ? <Card><Empty icon="✅" title="All caught up">Nothing waiting for review.</Empty></Card> :
        queue.map((s) => <Item key={s.id} s={s} onDone={(id) => { setQueue((q) => q.filter((x) => x.id !== id)); refresh() }} />)}
      {done.length > 0 && (
        <Card title={`Recently reviewed (${done.length})`}>
          <table className="table"><thead><tr><th></th><th>Correct plate</th><th>Model said</th><th></th><th>Reviewed</th></tr></thead>
            <tbody>{done.slice(0, 30).map((s) => (
              <tr key={s.id}><td><img src={cropUrl(s.id)} className="crop" alt="" /></td><td><Plate text={s.plate} size="sm" /></td>
                <td className="mono">{s.original || s.plate}</td><td>{s.original && s.original !== s.plate ? <span className="tag warn">corrected</span> : <span className="tag">confirmed</span>}</td>
                <td className="small">{fmtTime(s.reviewed_ts)}</td></tr>))}</tbody></table>
        </Card>
      )}
    </div>
  )
}
