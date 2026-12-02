import React from 'react'
import { useApp } from '../ctx.jsx'
import { Plate } from './ui.jsx'

export default function Toasts() {
  const { toasts, dismiss } = useApp()
  return (
    <div className="toasts">
      {toasts.map((t) => (
        <div key={t.id} className={`toast toast-${t.severity}`}>
          <div className="row between"><b>{t.title}</b><button className="x" onClick={() => dismiss(t.id)}>×</button></div>
          {t.plate && <div style={{ margin: '4px 0' }}><Plate text={t.plate} size="sm" /></div>}
          <div className="small">{t.text}</div>
        </div>
      ))}
    </div>
  )
}
