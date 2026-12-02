import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Plate, WatchBadge, Empty } from '../components/ui.jsx'
import WatchForm from '../components/WatchForm.jsx'
import { CATEGORIES, ago, fmtTime, normPlate, download, toCSV } from '../utils.js'

export default function Watchlist() {
  const { tick, refresh, toast, can } = useApp()
  const isAdmin = can('admin')
  const [items, setItems] = useState([]), [filter, setFilter] = useState(''), [q, setQ] = useState('')
  const [bulk, setBulk] = useState(false), [bulkText, setBulkText] = useState('')
  const fileRef = useRef()
  useEffect(() => { api.watchlist().then(setItems).catch(() => {}) }, [tick])

  async function toggle(w) { await api.patchWatch(w.id, { active: !w.active }); refresh() }
  async function remove(w) { if (confirm(`Remove ${w.plate}?`)) { await api.deleteWatch(w.id); refresh() } }
  async function importBulk() {
    const rows = bulkText.split(/\r?\n/).map((l) => l.split(/[,;\t]/).map((x) => x.trim())).filter((r) => r[0] && normPlate(r[0]).length >= 4 && normPlate(r[0]) !== 'PLATE')
    const valid = Object.keys(CATEGORIES)
    const res = await api.addWatchBulk(rows.map(([plate, category, ...reason]) => ({
      plate: normPlate(plate), category: valid.includes((category || '').toLowerCase()) ? category.toLowerCase() : 'wanted', reason: reason.join(', ') })))
    toast({ severity: res.errors.length ? 'medium' : 'info', title: 'Import finished', text: `${res.added} added${res.errors.length ? `, ${res.errors.length} skipped` : ''}` })
    setBulkText(''); setBulk(false); refresh()
  }
  const shown = items.filter((w) => (!filter || w.category === filter) && (!q || w.plate.includes(normPlate(q))))
  const counts = Object.fromEntries(Object.keys(CATEGORIES).map((k) => [k, items.filter((w) => w.category === k).length]))

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Watchlist</h2><div className="muted small">Plates that raise an alert when seen. Near-misses (1 character different) also alert for stolen / wanted / blacklist.</div></div>
        <div className="row gap">
          <button onClick={() => download('watchlist.csv', toCSV(items.map((w) => ({ plate: w.plate, category: w.category, reason: w.reason, active: w.active, hits: w.hits, last_seen: fmtTime(w.last_seen) }))), 'text/csv')} disabled={!items.length}>Export</button>
          {isAdmin && <button onClick={() => setBulk((x) => !x)}>Bulk import</button>}
        </div>
      </div>
      {isAdmin ? <Card title="Add plate"><WatchForm /></Card> : <div className="muted small">Only admins can change the watchlist.</div>}
      {bulk && (
        <Card title="Bulk import" right={<button className="link-btn" onClick={() => fileRef.current.click()}>load CSV file</button>}>
          <input ref={fileRef} type="file" accept=".csv,.txt" hidden onChange={async (e) => { const f = e.target.files[0]; if (f) setBulkText(await f.text()) }} />
          <div className="muted small">One plate per line: <span className="mono">plate, category, reason</span> — category is stolen / wanted / blacklist / vip / staff.</div>
          <textarea rows="6" value={bulkText} onChange={(e) => setBulkText(e.target.value)} placeholder={'MH12AB1234, stolen, FIR 123/2026\nKA01XY9999, vip, Director'} />
          <button className="primary" onClick={importBulk} disabled={!bulkText.trim()}>Import</button>
        </Card>
      )}
      <Card>
        <div className="filters">
          <input className="mono" placeholder="Find plate…" value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="seg">
            <button className={!filter ? 'on' : ''} onClick={() => setFilter('')}>All ({items.length})</button>
            {Object.entries(CATEGORIES).map(([k, v]) => <button key={k} className={filter === k ? 'on' : ''} onClick={() => setFilter(k)}>{v.label} ({counts[k]})</button>)}
          </div>
        </div>
        {shown.length === 0 ? <Empty icon="📋" title="No plates on the watchlist">Add stolen, wanted or VIP plates above.</Empty> : (
          <table className="table">
            <thead><tr><th>Plate</th><th>Category</th><th>Reason</th><th>Times seen</th><th>Last seen</th><th>Active</th><th></th></tr></thead>
            <tbody>{shown.map((w) => (
              <tr key={w.id} className={w.active ? '' : 'dim'}>
                <td><Plate text={w.plate} size="sm" /></td><td><WatchBadge watch={w} small /></td><td className="small">{w.reason}</td>
                <td className="strong">{w.hits}</td><td className="small">{w.last_seen ? ago(w.last_seen) : 'never'}</td>
                <td><label className="switch"><input type="checkbox" checked={w.active} disabled={!isAdmin} onChange={() => toggle(w)} /><span /></label></td>
                <td>{isAdmin && <button className="link-btn danger-text" onClick={() => remove(w)}>remove</button>}</td>
              </tr>))}</tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
