import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Tile, Plate, Crop, Badge, WatchBadge, SevBadge, Empty } from '../components/ui.jsx'
import { BarSeries, Donut, HBars } from '../components/charts.jsx'
import { stateName, ago } from '../utils.js'

const RANGES = [[24, '24 hours'], [168, '7 days'], [720, '30 days']]

export default function Overview({ go }) {
  const { tick } = useApp()
  const [hours, setHours] = useState(24)
  const [s, setS] = useState(null), [recent, setRecent] = useState([]), [alerts, setAlerts] = useState([])
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    const load = () => Promise.all([api.stats(hours), api.sightings({ limit: 12 }), api.alerts({ limit: 8 })])
      .then(([st, si, al]) => { if (!alive) return; setS(st); setRecent(si.items); setAlerts(al.items); setErr('') })
      .catch((e) => alive && setErr(e.message))
    load(); const t = setInterval(load, 10000)
    return () => { alive = false; clearInterval(t) }
  }, [hours, tick])

  if (err && !s) return <div className="error">Could not load dashboard: {err}</div>
  if (!s) return <div className="muted">Loading…</div>

  const labels = s.series.map((_, i) => {
    const d = new Date((s.series_start + i * s.step) * 1000)
    return s.step === 3600 ? d.toLocaleString([], { weekday: hours > 24 ? 'short' : undefined, hour: '2-digit', minute: '2-digit' })
                           : d.toLocaleDateString([], { day: '2-digit', month: 'short' })
  })
  const noData = s.total === 0 && recent.length === 0

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Overview</h2><div className="muted small">Live picture of vehicles seen, alerts and data quality. Refreshes every 10 s.</div></div>
        <div className="seg">{RANGES.map(([h, l]) => <button key={h} className={hours === h ? 'on' : ''} onClick={() => setHours(h)}>{l}</button>)}</div>
      </div>

      {noData && (
        <div className="getting-started">
          <Card title="Get started">
            <div className="gs-grid">
              <div className="gs" onClick={() => go('detect')}><div className="gs-n">1</div><b>Upload photos</b><span className="muted small">Read plates from images of cars</span></div>
              <div className="gs" onClick={() => go('live')}><div className="gs-n">2</div><b>Start a camera</b><span className="muted small">Read plates continuously and log vehicles</span></div>
              <div className="gs" onClick={() => go('watchlist')}><div className="gs-n">3</div><b>Add a watchlist</b><span className="muted small">Get alerted when stolen / wanted plates appear</span></div>
            </div>
          </Card>
        </div>
      )}

      <div className="tiles">
        <Tile label="Vehicles seen" value={s.total} sub={`${s.unique} unique plates`} onClick={() => go('search')} />
        <Tile label="Alerts" value={s.alerts.total} sub={`${s.alerts.unack} open · ${s.alerts.high} high`} tone={s.alerts.unack ? 'danger' : ''} onClick={() => go('alerts')} />
        <Tile label="Watchlist" value={s.watchlist.active} sub={`${s.watchlist.risky} stolen / wanted / blacklist`} onClick={() => go('watchlist')} />
        <Tile label="Needs review" value={s.review_pending} sub="readers disagreed" tone={s.review_pending ? 'warn' : ''} onClick={() => go('review')} />
        <Tile label="Readers agree" value={s.agree_pct == null ? '—' : `${s.agree_pct}%`} sub="your model vs pretrained OCR" />
        <Tile label="Distant plates" value={`${s.distant_pct}%`} sub="read by pretrained OCR" />
      </div>

      <div className="grid-2-1">
        <Card title={`Vehicles per ${s.step === 3600 ? 'hour' : 'day'}`}>
          {s.total ? <BarSeries values={s.series} labels={labels} /> : <Empty icon="📈" title="No sightings in this period" />}
        </Card>
        <Card title="Read quality">
          <Donut parts={[
            { label: 'OK (both agree)', value: s.status.OK || 0, color: '#16a34a' },
            { label: 'Needs review', value: s.status.CHECK || 0, color: '#f59e0b' },
            { label: 'Reviewed', value: s.status.REVIEWED || 0, color: '#2563eb' },
          ]} />
        </Card>
      </div>

      <div className="grid-3">
        <Card title="Recent alerts" right={<button className="link-btn" onClick={() => go('alerts')}>all alerts →</button>}>
          {alerts.length === 0 && <Empty icon="🛡" title="No alerts">Add plates to the watchlist to get alerts.</Empty>}
          {alerts.map((a) => (
            <div key={a.id} className={`feed-row ${a.acknowledged ? 'dim' : ''}`}>
              <SevBadge severity={a.severity} />
              <div className="grow"><Plate text={a.plate} size="sm" /><div className="small">{a.message}</div></div>
              <span className="muted small">{ago(a.ts)}</span>
            </div>
          ))}
        </Card>
        <Card title="Latest vehicles" right={<button className="link-btn" onClick={() => go('search')}>search →</button>}>
          {recent.length === 0 && <Empty icon="🚗" title="Nothing yet" />}
          {recent.map((r) => (
            <div key={r.id} className="feed-row">
              <Crop id={r.id} h={30} />
              <div className="grow"><Plate text={r.plate} size="sm" /> <WatchBadge watch={r.watch} small /><div className="muted small">{r.camera || r.source} · {ago(r.ts)}</div></div>
              <Badge status={r.status} />
            </div>
          ))}
        </Card>
        <div className="stack">
          <Card title="By state">
            {s.states.length ? <HBars rows={s.states.map(([c, n]) => [stateName(c), n, c])} /> : <div className="muted small">No data.</div>}
          </Card>
          <Card title="Repeat vehicles">
            {s.repeat.length === 0 && <div className="muted small">No vehicle seen more than once.</div>}
            {s.repeat.map((r) => <div key={r.plate} className="row between feed-row"><Plate text={r.plate} size="sm" /><span className="strong">{r.count}×</span></div>)}
          </Card>
        </div>
      </div>
    </div>
  )
}
