import React from 'react'
import { useApp } from '../ctx.jsx'
import { CATEGORIES } from '../utils.js'
import { cropUrl } from '../api.js'

export function Badge({ status }) {
  return <span className={`badge badge-${(status || '').toLowerCase()}`}>{status}</span>
}

export function WatchBadge({ watch, small }) {
  if (!watch) return null
  const c = CATEGORIES[watch.category] || { label: watch.category, color: '#475569' }
  return <span className={`wbadge ${small ? 'sm' : ''}`} style={{ background: c.color }} title={watch.reason || ''}>
    {c.risky ? '⚠ ' : '★ '}{c.label}{!watch.active && ' (off)'}
  </span>
}

export function SevBadge({ severity }) {
  return <span className={`sev sev-${severity}`}>{severity}</span>
}

/** Plate number in "number plate" style; click opens the vehicle profile */
export function Plate({ text, size = 'md', noLink }) {
  const { openVehicle } = useApp()
  if (!text) return <span className="muted">—</span>
  if (String(text).includes('•')) noLink = true          // masked for viewers
  return (
    <span className={`plate plate-${size} ${noLink ? '' : 'link'}`} onClick={noLink ? undefined : (e) => { e.stopPropagation(); openVehicle(text) }}
          title={noLink ? undefined : 'Open vehicle profile'}>
      {text}
    </span>
  )
}

export function Crop({ id, h = 36 }) {
  const { can } = useApp()
  if (!can('operator')) return <span className="crop-hidden" style={{ height: h, width: h * 2.6 }} title="Photos hidden for viewers">🔒</span>
  return id ? <img className="crop" style={{ height: h }} src={cropUrl(id)} alt="" loading="lazy" /> : null
}

export function Card({ title, right, children, className = '' }) {
  return (
    <div className={`card ${className}`}>
      {(title || right) && <div className="card-head"><h3>{title}</h3><div>{right}</div></div>}
      {children}
    </div>
  )
}

export function Empty({ icon = '∅', title, children }) {
  return <div className="empty"><div className="empty-icon">{icon}</div><div className="strong">{title}</div><div className="muted small">{children}</div></div>
}

export function Tile({ label, value, sub, tone, onClick }) {
  return (
    <div className={`tile ${tone || ''} ${onClick ? 'clickable' : ''}`} onClick={onClick}>
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  )
}
