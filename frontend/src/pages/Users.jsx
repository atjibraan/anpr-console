import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card } from '../components/ui.jsx'
import { fmtTime, ago } from '../utils.js'

const ROLE_INFO = {
  admin: 'Everything: users, settings, audit log, watchlist edits, exports',
  operator: 'Daily work: photos, live camera, videos, review queue, acknowledge alerts, notes',
  viewer: 'Read-only dashboards & search. Plate numbers masked, photos hidden',
}

export default function Users() {
  const { user, toast } = useApp()
  const [list, setList] = useState([]), [form, setForm] = useState({ username: '', password: '', role: 'operator' })
  const [reset, setReset] = useState(null), [newPw, setNewPw] = useState('')
  const load = () => api.users().then(setList).catch(() => {})
  useEffect(() => { load() }, [])
  const run = async (fn, okMsg) => { try { await fn(); okMsg && toast({ severity: 'info', title: okMsg }); load() } catch (e) { toast({ severity: 'medium', title: 'Not saved', text: e.message }) } }

  return (
    <div className="page">
      <div className="page-head"><div><h2>Users</h2><div className="muted small">Who can sign in, and what they can do.</div></div></div>
      <Card title="Add user">
        <form className="row wrap gap" onSubmit={(e) => { e.preventDefault(); run(() => api.addUser(form), `User ${form.username} added`).then(() => setForm({ username: '', password: '', role: 'operator' })) }}>
          <input placeholder="username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required />
          <input placeholder="password (8+ chars, letters & numbers)" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required style={{ width: 280 }} autoComplete="new-password" />
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{Object.keys(ROLE_INFO).map((r) => <option key={r}>{r}</option>)}</select>
          <button className="primary">Add</button>
        </form>
        <div className="role-help">{Object.entries(ROLE_INFO).map(([r, t]) => <div key={r}><span className={`role role-${r}`}>{r}</span> <span className="muted small">{t}</span></div>)}</div>
      </Card>
      <Card>
        <table className="table">
          <thead><tr><th>User</th><th>Role</th><th>Last sign-in</th><th>Created</th><th>Active</th><th></th></tr></thead>
          <tbody>{list.map((u) => (
            <tr key={u.id} className={u.active ? '' : 'dim'}>
              <td className="strong">{u.username}{u.id === user.id && <span className="muted small"> (you)</span>}</td>
              <td><select value={u.role} onChange={(e) => run(() => api.editUser(u.id, { role: e.target.value }), 'Role changed')}>{Object.keys(ROLE_INFO).map((r) => <option key={r}>{r}</option>)}</select></td>
              <td className="small">{u.last_login ? ago(u.last_login) : 'never'}</td>
              <td className="small">{fmtTime(u.created_ts)}</td>
              <td><label className="switch"><input type="checkbox" checked={u.active} onChange={() => run(() => api.editUser(u.id, { active: !u.active }), u.active ? 'User disabled' : 'User enabled')} /><span /></label></td>
              <td className="row gap">
                {reset === u.id ? (
                  <form className="row gap" onSubmit={(e) => { e.preventDefault(); run(() => api.editUser(u.id, { password: newPw }), 'Password reset').then(() => { setReset(null); setNewPw('') }) }}>
                    <input type="password" placeholder="new password" value={newPw} onChange={(e) => setNewPw(e.target.value)} autoComplete="new-password" /><button className="small-btn">Set</button>
                    <button type="button" className="link-btn" onClick={() => setReset(null)}>cancel</button>
                  </form>
                ) : <button className="link-btn" onClick={() => setReset(u.id)}>reset password</button>}
                {u.id !== user.id && <button className="link-btn danger-text" onClick={() => confirm(`Delete ${u.username}?`) && run(() => api.deleteUser(u.id), 'User deleted')}>delete</button>}
              </td>
            </tr>))}</tbody>
        </table>
      </Card>
    </div>
  )
}
