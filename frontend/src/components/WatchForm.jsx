import React, { useState } from 'react'
import { api } from '../api.js'
import { CATEGORIES, normPlate } from '../utils.js'
import { useApp } from '../ctx.jsx'

/** Add / update a watchlist entry. */
export default function WatchForm({ plate = '', category = 'wanted', reason = '', onDone, compact }) {
  const { toast, refresh } = useApp()
  const [p, setP] = useState(plate), [c, setC] = useState(category), [r, setR] = useState(reason), [busy, setBusy] = useState(false)
  async function save(e) {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await api.addWatch({ plate: normPlate(p), category: c, reason: r })
      toast({ severity: 'info', title: 'Watchlist updated', text: `${res.plate} → ${CATEGORIES[c].label}` })
      refresh(); onDone && onDone()
      if (!plate) { setP(''); setR('') }
    } catch (err) { toast({ severity: 'medium', title: 'Could not save', text: err.message }) }
    setBusy(false)
  }
  return (
    <form className={`watch-form ${compact ? 'compact' : ''}`} onSubmit={save}>
      <input className="mono" placeholder="Plate e.g. MH12AB1234" value={p} onChange={(e) => setP(e.target.value.toUpperCase())}
             disabled={!!plate} required />
      <select value={c} onChange={(e) => setC(e.target.value)}>
        {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
      </select>
      <input placeholder="Reason / note (optional)" value={r} onChange={(e) => setR(e.target.value)} className="grow" />
      <button className="primary" disabled={busy || normPlate(p).length < 4}>{plate ? 'Save' : 'Add'}</button>
    </form>
  )
}
