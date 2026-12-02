import React, { useEffect, useState } from 'react'
import { api, API_URL } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card } from './ui.jsx'
import { ago, fmtTime } from '../utils.js'

const EVENT = { installed: 'Installed', confirmed: 'Confirmed healthy', rolled_back: 'Rolled back', install_failed: 'Install failed' }

/** Full-screen overlay while the app restarts into the new version. */
function Restarting({ to }) {
  const [msg, setMsg] = useState('Installing the update…')
  useEffect(() => {
    let stop = false; const t0 = Date.now(); let wentDown = false
    const poll = async () => {
      while (!stop) {
        try {
          const r = await fetch(`${API_URL}/health`, { cache: 'no-store' }); const j = await r.json()
          if (j.version === to) { setMsg(`Updated to ${to} — reloading…`); setTimeout(() => location.reload(), 800); return }
          if (wentDown) setMsg('Starting the new version…')
        } catch { wentDown = true; setMsg('Restarting…') }
        if (Date.now() - t0 > 180000) { setMsg('Taking longer than expected — the update may have been rolled back. Reloading…'); setTimeout(() => location.reload(), 2500); return }
        await new Promise((r) => setTimeout(r, 1500))
      }
    }
    poll(); return () => { stop = true }
  }, [to])
  return <div className="modal-bg"><div className="modal center"><div className="spinner" /><h3>{msg}</h3><div className="muted small">Your data and settings are kept. If the new version doesn't start, the previous one comes back automatically.</div></div></div>
}

export default function Updates() {
  const { toast } = useApp()
  const [st, setSt] = useState(null), [info, setInfo] = useState(null), [busy, setBusy] = useState(''), [restart, setRestart] = useState(null)
  const load = () => api.updateStatus().then((s) => { setSt(s); if (s.available) setInfo(s.available) }).catch(() => {})
  useEffect(() => { load() }, [])
  if (!st) return null
  const check = async () => {
    setBusy('check')
    try { const i = await api.updateCheck(); setInfo(i); if (!i.newer) toast({ severity: 'info', title: 'You have the latest version', text: st.app_version }) }
    catch (e) { toast({ severity: 'medium', title: 'Update check failed', text: e.message }) }
    setBusy(''); load()
  }
  const install = async () => {
    if (!confirm(`Install version ${info.version} and restart the app now? (about 10–30 seconds)`)) return
    setBusy('install')
    try { await api.updateInstall(); setRestart(info.version) }
    catch (e) { toast({ severity: 'medium', title: 'Update not installed', text: e.message }); setBusy('') }
  }
  return (
    <Card title="Updates" right={<span className="muted small">app <b>{st.app_version}</b> · runtime {st.runtime_version}</span>}>
      {restart && <Restarting to={restart} />}
      {!st.ota && <div className="warn-banner small">Developer mode (running from source). Updates are installed only in the desktop app built with build_exe.bat; here you update with the new code / git.</div>}
      {st.ota && !st.signing_key && <div className="warn-banner small">This installation has no update signing key. Rebuild once with build_exe.bat to enable updates.</div>}
      {st.last_error && <div className="error small">{st.last_error}</div>}
      {st.trial && <div className="muted small">Newly installed version is being checked — it's kept after one healthy minute.</div>}
      <div className="row wrap gap" style={{ margin: '10px 0' }}>
        <button onClick={check} disabled={!!busy}>{busy === 'check' ? 'Checking…' : 'Check for updates'}</button>
        <label className="row gap small"><input type="checkbox" checked={st.settings?.auto_check !== false}
          onChange={async (e) => { await api.updateSettings({ auto_check: e.target.checked }); load() }} />check automatically once a day</label>
        <span className="muted small">{st.last_check ? `last checked ${ago(st.last_check)}` : 'not checked yet'} · source: github.com/{st.repo || '—'}</span>
      </div>
      {info && (info.newer ? (
        <div className="update-box">
          <div className="row between wrap gap">
            <div><div className="strong">Version {info.version} is available</div><div className="muted small">{fmtTime(info.published && Date.parse(info.published) / 1000)} · {(info.size / 1024).toFixed(0)} KB download</div></div>
            {info.failed_before
              ? <span className="warn-text small">This version failed to start here and was rolled back — waiting for a fixed release.</span>
              : info.needs_full_installer
              ? <a className="btn-link" href={info.full_installer_url} target="_blank" rel="noreferrer">Needs the full installer → download</a>
              : <button className="primary" onClick={install} disabled={!!busy || !st.ota || !st.signing_key}>{busy === 'install' ? 'Downloading…' : 'Install & restart'}</button>}
          </div>
          {info.notes && <div className="notes">{info.notes}</div>}
        </div>
      ) : <div className="ok-text small">✓ Up to date (latest published: {info.version})</div>)}
      {st.history?.length > 0 && (
        <details className="small" style={{ marginTop: 10 }}><summary className="muted">Update history</summary>
          {st.history.slice().reverse().map((h, i) => <div key={i} className="muted">{fmtTime(h.ts)} — {EVENT[h.event] || h.event} {h.version || ''} {h.reason ? `(${h.reason})` : ''}{h.error ? `: ${h.error}` : ''}</div>)}
        </details>
      )}
      <div className="muted xs" style={{ marginTop: 8 }}>Updates are verified with your signing key before installing. Data, settings, cameras and your model are never touched.</div>
    </Card>
  )
}
