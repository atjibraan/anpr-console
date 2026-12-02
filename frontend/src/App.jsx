import React, { useEffect, useState } from 'react'
import { AppProvider, useApp, RANK } from './ctx.jsx'
import { API_URL, api } from './api.js'
import Overview from './pages/Overview.jsx'
import Ask from './pages/Ask.jsx'
import Detect from './pages/Detect.jsx'
import Live from './pages/Live.jsx'
import Videos from './pages/Videos.jsx'
import Cameras from './pages/Cameras.jsx'
import Speed from './pages/Speed.jsx'
import Search from './pages/Search.jsx'
import Review from './pages/Review.jsx'
import Watchlist from './pages/Watchlist.jsx'
import Alerts from './pages/Alerts.jsx'
import Users from './pages/Users.jsx'
import Settings from './pages/Settings.jsx'
import Audit from './pages/Audit.jsx'
import Login from './pages/Login.jsx'
import VehicleDrawer from './components/VehicleDrawer.jsx'
import Toasts from './components/Toasts.jsx'
import { normPlate } from './utils.js'

// [key, icon, label, minimum role]
const NAV = [
  ['overview', '◧', 'Overview', 'viewer'], ['ask', '✦', 'Ask', 'viewer'],
  ['cameras', '📷', 'Cameras', 'operator'], ['speed', '⏱', 'Section speed', 'viewer'], ['live', '◉', 'Browser camera', 'operator'], ['detect', '⬆', 'Detect photos', 'operator'], ['videos', '▶', 'Video files', 'operator'],
  ['search', '⌕', 'Search', 'viewer'], ['alerts', '⚠', 'Alerts', 'viewer'], ['watchlist', '☰', 'Watchlist', 'viewer'],
  ['review', '✎', 'Review', 'operator'],
  ['-', '', 'Admin', 'admin'],
  ['users', '👤', 'Users', 'admin'], ['settings', '⚙', 'Settings', 'admin'], ['audit', '🗒', 'Audit log', 'admin'],
]

function PasswordDialog({ onClose }) {
  const { toast } = useApp()
  const [o, setO] = useState(''), [n, setN] = useState(''), [err, setErr] = useState('')
  return (
    <div className="modal-bg" onClick={onClose}>
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={async (e) => {
        e.preventDefault(); setErr('')
        try { await api.changePassword(o, n); toast({ severity: 'info', title: 'Password changed' }); onClose() } catch (e2) { setErr(e2.message) }
      }}>
        <h3>Change password</h3>
        <label>Current password<input type="password" value={o} onChange={(e) => setO(e.target.value)} autoComplete="current-password" required /></label>
        <label>New password<input type="password" value={n} onChange={(e) => setN(e.target.value)} autoComplete="new-password" required /></label>
        {err && <div className="error">{err}</div>}
        <div className="row gap"><button className="primary">Save</button><button type="button" onClick={onClose}>Cancel</button></div>
      </form>
    </div>
  )
}

function Shell() {
  const { apiStatus, unack, openVehicle, user, can, logout } = useApp()
  const allowed = (k) => { const n = NAV.find((x) => x[0] === k); return n && can(n[3]) }
  const [page, setPage] = useState(() => location.hash.slice(1) || 'overview')
  const [quick, setQuick] = useState(''), [menu, setMenu] = useState(false), [pw, setPw] = useState(false)
  const [ver, setVer] = useState(null), [upd, setUpd] = useState(null)
  useEffect(() => { api.version().then(setVer).catch(() => {}); if (can('admin')) api.updateStatus().then((s) => setUpd(s.available)).catch(() => {}) }, [user])
  useEffect(() => { if (!allowed(page)) setPage('overview') }, [user])
  useEffect(() => { location.hash = page }, [page])
  const go = (k) => allowed(k) && setPage(k)

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand"><span className="logo">▣</span><div><div>ANPR Console</div><div className="brand-sub">Traffic & security</div></div></div>
        <nav>
          {NAV.filter((n) => can(n[3])).map(([k, icon, label]) => k === '-' ? <div key={k} className="nav-sep">{label}</div> : (
            <button key={k} className={`nav ${page === k ? 'active' : ''}`} onClick={() => setPage(k)}>
              <span className="nav-icon">{icon}</span>{label}
              {k === 'alerts' && unack > 0 && <span className="count danger">{unack}</span>}
              {k === 'settings' && upd?.newer && <span className="count" title={`Version ${upd.version} available`}>1</span>}
            </button>
          ))}
        </nav>
        <div className="side-foot">
          <div className={`api ${apiStatus}`} title={API_URL}>● API {apiStatus}</div>
          <div className="muted xs">Plates & images are encrypted on the server and auto-deleted after the retention period.</div>
          {ver && <div className="muted xs">Version {ver.app}{upd?.newer ? ` · ${upd.version} available` : ''}</div>}
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <form onSubmit={(e) => { e.preventDefault(); const p = normPlate(quick); if (p.length >= 4) { openVehicle(p); setQuick('') } }} className="quick">
            <span>⌕</span><input className="mono" placeholder="Look up a plate…  (MH12AB1234 + Enter)" value={quick} onChange={(e) => setQuick(e.target.value.toUpperCase())} />
          </form>
          <button className={`bell ${unack ? 'ringing' : ''}`} onClick={() => go('alerts')} title="Open alerts">🔔{unack > 0 && <span className="count danger">{unack}</span>}</button>
          <div className="usermenu">
            <button className="user-btn" onClick={() => setMenu((m) => !m)}>
              <span className="avatar">{user.username[0].toUpperCase()}</span><span>{user.username}</span><span className={`role role-${user.role}`}>{user.role}</span>
            </button>
            {menu && <div className="menu" onMouseLeave={() => setMenu(false)}>
              <button onClick={() => { setPw(true); setMenu(false) }}>Change password</button>
              <button onClick={logout}>Sign out</button>
            </div>}
          </div>
        </header>
        {apiStatus === 'offline' && <div className="error banner">Can't reach the API at {API_URL}.</div>}
        {user.role === 'viewer' && <div className="viewer-banner">Viewer access: plate numbers are partly hidden and photos are not shown.</div>}
        <main>
          {page === 'overview' && <Overview go={go} />}
          <div hidden={page !== 'ask'}><Ask /></div>
          {can('operator') && <>
            <div hidden={page !== 'live'}><Live /></div>
            <div hidden={page !== 'detect'}><Detect /></div>
            <div hidden={page !== 'videos'}><Videos /></div>
          </>}
          {page === 'cameras' && can('operator') && <Cameras />}
          {page === 'speed' && <Speed />}
          {page === 'search' && <Search />}
          {page === 'alerts' && <Alerts />}
          {page === 'watchlist' && <Watchlist />}
          {page === 'review' && can('operator') && <Review />}
          {page === 'users' && can('admin') && <Users />}
          {page === 'settings' && can('admin') && <Settings />}
          {page === 'audit' && can('admin') && <Audit />}
        </main>
      </div>
      <VehicleDrawer />
      <Toasts />
      {pw && <PasswordDialog onClose={() => setPw(false)} />}
    </div>
  )
}

function Gate() {
  const { user } = useApp()
  if (user === undefined) return <div className="login-wrap"><div className="spinner" /></div>
  if (!user) return <><Login /><Toasts /></>
  return <Shell key={user.id} />
}

export default function App() { return <AppProvider><Gate /></AppProvider> }
