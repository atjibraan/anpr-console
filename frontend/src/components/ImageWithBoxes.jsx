import React from 'react'
import { CATEGORIES } from '../utils.js'

export function plateColor(p) {
  if (p.watch && p.watch.active && CATEGORIES[p.watch.category]?.risky) return '#dc2626'
  if (p.watch && p.watch.active) return CATEGORIES[p.watch.category]?.color || '#7c3aed'
  return p.status === 'OK' ? '#16a34a' : p.status === 'REVIEWED' ? '#2563eb' : '#f59e0b'
}

/** Image (or video) with plate boxes drawn on top; boxes in original-image pixels. */
export default function ImageWithBoxes({ src, width, height, plates, selected, onSelect, children }) {
  return (
    <div className="imgbox">
      {src ? <img src={src} alt="" /> : children}
      {width > 0 && (
        <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
          {plates.map((p, i) => {
            const [x1, y1, x2, y2] = p.box, color = plateColor(p)
            const fs = Math.max(14, width / 55), label = p.plate + (p.status === 'CHECK' ? ' ?' : '') + (p.watch?.active && CATEGORIES[p.watch.category]?.risky ? ` ⚠ ${p.watch.category.toUpperCase()}` : '')
            const ly = y1 - fs * 1.4 > 0 ? y1 - fs * 1.4 : y2 + 4
            return (
              <g key={i} onClick={() => onSelect && onSelect(i)} style={{ cursor: onSelect ? 'pointer' : 'default' }}>
                <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1} fill={selected === i ? `${color}33` : 'none'}
                      stroke={color} strokeWidth={Math.max(3, width / 300)} rx="3" />
                <rect x={x1} y={ly} width={label.length * fs * 0.62 + fs * 0.6} height={fs * 1.35} fill={color} rx="3" />
                <text x={x1 + fs * 0.3} y={ly + fs * 1.02} fill="#fff" fontSize={fs} fontWeight="700"
                      fontFamily="ui-monospace, Menlo, Consolas, monospace">{label}</text>
              </g>
            )
          })}
        </svg>
      )}
    </div>
  )
}
