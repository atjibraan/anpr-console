import React, { useState } from 'react'

/** Bar chart for a time series. labels[i] shown on hover. */
export function BarSeries({ values, labels, height = 160, color = '#4f46e5' }) {
  const [hover, setHover] = useState(null)
  const max = Math.max(1, ...values)
  const n = values.length, W = 600, H = height, gap = n > 40 ? 1 : 3, bw = (W - gap * (n - 1)) / n
  const ticks = [0, Math.ceil(max / 2), max]
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W + 30} ${H + 22}`} preserveAspectRatio="none" style={{ width: '100%', height: H + 22 }}>
        {ticks.map((t) => {
          const y = H - (t / max) * (H - 8)
          return <g key={t}><line x1="30" x2={W + 30} y1={y} y2={y} stroke="#e2e8f0" /><text x="24" y={y + 4} textAnchor="end" fontSize="11" fill="#94a3b8">{t}</text></g>
        })}
        {values.map((v, i) => {
          const h = (v / max) * (H - 8), x = 30 + i * (bw + gap)
          return <rect key={i} x={x} y={H - h} width={Math.max(1, bw)} height={Math.max(v ? 2 : 0, h)} rx="2"
                       fill={hover === i ? '#312e81' : color} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
        })}
        {[0, Math.floor(n / 2), n - 1].map((i) => labels[i] && (
          <text key={i} x={30 + i * (bw + gap) + bw / 2} y={H + 16} fontSize="11" fill="#94a3b8"
                textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}>{labels[i]}</text>
        ))}
      </svg>
      {hover != null && <div className="chart-tip">{labels[hover]}: <b>{values[hover]}</b></div>}
    </div>
  )
}

/** Donut with legend. parts: [{label, value, color}] */
export function Donut({ parts, size = 130 }) {
  const total = parts.reduce((s, p) => s + p.value, 0)
  const r = 50, c = 2 * Math.PI * r
  let acc = 0
  return (
    <div className="donut">
      <svg viewBox="0 0 120 120" width={size} height={size}>
        <circle cx="60" cy="60" r={r} fill="none" stroke="#f1f5f9" strokeWidth="16" />
        {total > 0 && parts.map((p) => {
          const len = (p.value / total) * c, el = (
            <circle key={p.label} cx="60" cy="60" r={r} fill="none" stroke={p.color} strokeWidth="16"
                    strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-acc} transform="rotate(-90 60 60)" />)
          acc += len; return el
        })}
        <text x="60" y="58" textAnchor="middle" fontSize="22" fontWeight="800" fill="#0f172a">{total}</text>
        <text x="60" y="76" textAnchor="middle" fontSize="10" fill="#64748b">plates</text>
      </svg>
      <div className="legend">
        {parts.map((p) => (
          <div key={p.label}><span className="dot" style={{ background: p.color }} />{p.label}
            <b>{p.value}</b><span className="muted small">{total ? Math.round((p.value / total) * 100) : 0}%</span></div>
        ))}
      </div>
    </div>
  )
}

/** Horizontal bars: rows [[label, value]] */
export function HBars({ rows, onClick }) {
  const max = Math.max(1, ...rows.map((r) => r[1]))
  return (
    <div className="hbars">
      {rows.map(([label, v, key]) => (
        <div key={key || label} className={`hbar ${onClick ? 'clickable' : ''}`} onClick={() => onClick && onClick(key || label)}>
          <span className="hbar-label">{label}</span>
          <div className="hbar-track"><div style={{ width: `${(v / max) * 100}%` }} /></div>
          <span className="hbar-n">{v}</span>
        </div>
      ))}
    </div>
  )
}
