import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Card, Empty } from '../components/ui.jsx'
import { fmtTime, download, toCSV } from '../utils.js'

const LABEL = {
  login: 'Signed in', logout: 'Signed out', login_failed: 'Failed sign-in', login_blocked: 'Sign-in blocked', setup_admin: 'Created first admin',
  search: 'Searched plate', vehicle_view: 'Opened vehicle profile', ask: 'Asked a question', detect_photo: 'Read photo', video_upload: 'Uploaded video',
  review: 'Reviewed plate', alert_ack: 'Acknowledged alert', alert_ack_all: 'Acknowledged all alerts', watchlist_add: 'Watchlist add/update',
  watchlist_edit: 'Watchlist edit', watchlist_remove: 'Watchlist remove', export_training: 'Exported training data', add_note: 'Added note',
  delete_note: 'Deleted note', delete_sighting: 'Deleted sighting', user_add: 'Added user', user_edit: 'Edited user', user_delete: 'Deleted user',
  password_change: 'Changed own password', settings_telegram: 'Changed Telegram settings', telegram_test: 'Sent Telegram test', denied: 'Access denied', purge: 'Purged old data',
}
const RISK = new Set(['login_failed', 'login_blocked', 'denied', 'export_training', 'user_delete', 'watchlist_remove', 'delete_sighting'])

export default function Audit() {
  const [f, setF] = useState({ username: '', action: '', q: '' }), [data, setData] = useState({ items: [], actions: [], total: 0 })
  useEffect(() => { const t = setTimeout(() => api.audit({ ...f, limit: 500 }).then(setData).catch(() => {}), 250); return () => clearTimeout(t) }, [f])
  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Audit log</h2><div className="muted small">Every sign-in, search, export, watchlist and settings change — who, what, when. Details are stored encrypted.</div></div>
        <button onClick={() => download(`audit_${Date.now()}.csv`, toCSV(data.items.map((i) => ({ time: fmtTime(i.ts), user: i.username, role: i.role, action: i.action, detail: i.detail, ip: i.ip }))), 'text/csv')} disabled={!data.items.length}>Export CSV</button>
      </div>
      <Card>
        <div className="filters">
          <input placeholder="User" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} style={{ width: 150 }} />
          <select value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })}><option value="">All actions</option>{data.actions.map((a) => <option key={a} value={a}>{LABEL[a] || a}</option>)}</select>
          <input className="grow" placeholder="Search details (e.g. a plate number)" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        </div>
        <div className="muted small" style={{ margin: '10px 0' }}>{data.total} event(s)</div>
        {data.items.length === 0 ? <Empty icon="🗒" title="No events" /> : (
          <table className="table compact">
            <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Details</th><th>IP</th></tr></thead>
            <tbody>{data.items.map((i) => (
              <tr key={i.id} className={RISK.has(i.action) ? 'risk-row' : ''}>
                <td className="small nowrap">{fmtTime(i.ts)}</td>
                <td>{i.username || '—'} {i.role && <span className={`role role-${i.role}`}>{i.role}</span>}</td>
                <td className="nowrap">{LABEL[i.action] || i.action}</td>
                <td className="mono xs detail">{i.detail}</td>
                <td className="xs muted">{i.ip}</td>
              </tr>))}</tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
