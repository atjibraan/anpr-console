import React, { useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'

export default function Login() {
  const { needsSetup, loadUser, apiStatus } = useApp()
  const [u, setU] = useState(needsSetup ? 'admin' : ''), [p, setP] = useState(''), [p2, setP2] = useState('')
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault(); setErr('')
    if (needsSetup && p !== p2) return setErr('The two passwords are different')
    setBusy(true)
    try { needsSetup ? await api.setup(u, p) : await api.login(u, p); await loadUser() }
    catch (e2) { setErr(e2.message) }
    setBusy(false)
  }
  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <div className="login-brand"><span className="logo">▣</span><div><b>ANPR Console</b><div className="muted small">Traffic & security</div></div></div>
        <h2>{needsSetup ? 'Create the admin account' : 'Sign in'}</h2>
        {needsSetup && <p className="muted small">First start: this account can add other users, edit the watchlist and change settings.</p>}
        <label>Username<input autoFocus value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" required /></label>
        <label>Password<input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete={needsSetup ? 'new-password' : 'current-password'} required /></label>
        {needsSetup && <label>Repeat password<input type="password" value={p2} onChange={(e) => setP2(e.target.value)} autoComplete="new-password" required /></label>}
        {needsSetup && <div className="muted xs">At least 8 characters, with letters and numbers.</div>}
        {err && <div className="error">{err}</div>}
        {apiStatus === 'offline' && <div className="error">The recognition server isn't running.</div>}
        <button className="primary big-btn" disabled={busy}>{busy ? '…' : needsSetup ? 'Create admin & continue' : 'Sign in'}</button>
      </form>
    </div>
  )
}
