import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card } from '../components/ui.jsx'
import { ago } from '../utils.js'
import Updates from '../components/Updates.jsx'

export default function Settings() {
  const { toast } = useApp()
  const [cfg, setCfg] = useState(null), [token, setToken] = useState(''), [bot, setBot] = useState(null)
  const [chats, setChats] = useState([]), [busy, setBusy] = useState(''), [ai, setAi] = useState(null)
  useEffect(() => {
    api.telegram().then((c) => { setCfg(c); setToken(c.token) }).catch(() => {})
    api.askStatus().then(setAi).catch(() => {})
  }, [])
  if (!cfg) return <div className="muted">Loading…</div>
  const set = (k, v) => setCfg({ ...cfg, [k]: v })
  const act = async (name, fn) => { setBusy(name); try { return await fn() } catch (e) { toast({ severity: 'medium', title: 'Telegram', text: e.message }) } finally { setBusy('') } }
  const known = [...chats, ...cfg.chats.filter((id) => !chats.some((c) => c.id === id)).map((id) => ({ id, title: `Chat ${id}`, type: 'saved' }))]

  return (
    <div className="page">
      <div className="page-head"><div><h2>Settings</h2><div className="muted small">Updates, alerts to phones and the local AI model.</div></div></div>
      <Updates />

      <Card title="Telegram alerts" right={<label className="row gap"><span className="small">Enabled</span><label className="switch"><input type="checkbox" checked={cfg.enabled} onChange={(e) => set('enabled', e.target.checked)} /><span /></label></label>}>
        <ol className="steps small">
          <li>In Telegram open <b>@BotFather</b>, send <span className="mono">/newbot</span>, and copy the token it gives you.</li>
          <li>Open your new bot and send it any message (or add it to your security group and post a message there).</li>
          <li>Paste the token below → <b>Check</b> → <b>Find chats</b> → tick who gets alerts → <b>Save</b> → <b>Send test</b>.</li>
        </ol>
        <div className="row wrap gap">
          <input className="mono grow" placeholder="Bot token, e.g. 123456:ABC-..." value={token} onChange={(e) => setToken(e.target.value)} />
          <button onClick={() => act('check', async () => { const b = await api.telegramCheck(token); setBot(b); toast({ severity: 'info', title: 'Token works', text: `@${b.bot}` }) })} disabled={!!busy}>{busy === 'check' ? '…' : 'Check'}</button>
          <button onClick={() => act('chats', async () => { const c = await api.telegramChats(token); setChats(c); if (!c.length) toast({ severity: 'low', title: 'No chats yet', text: 'Send your bot a message first, then try again.' }) })} disabled={!!busy}>{busy === 'chats' ? '…' : 'Find chats'}</button>
        </div>
        {bot && <div className="ok-text small">✓ Connected to @{bot.bot}</div>}
        <div className="chat-list">
          {known.length === 0 && <div className="muted small">No chats selected yet.</div>}
          {known.map((c) => (
            <label key={c.id} className="row gap small">
              <input type="checkbox" checked={cfg.chats.includes(c.id)} onChange={(e) => set('chats', e.target.checked ? [...cfg.chats, c.id] : cfg.chats.filter((x) => x !== c.id))} />
              <b>{c.title}</b><span className="muted">{c.type} · {c.id}</span>
            </label>))}
        </div>
        <div className="row wrap gap" style={{ marginTop: 10 }}>
          <label className="small">Send alerts of
            <select value={cfg.min_severity} onChange={(e) => set('min_severity', e.target.value)} style={{ marginLeft: 6 }}>
              <option value="high">high only (stolen / wanted)</option><option value="medium">medium and above</option><option value="low">low and above (incl. frequent vehicles)</option>
            </select></label>
          <label className="row gap small"><input type="checkbox" checked={cfg.send_photo} onChange={(e) => set('send_photo', e.target.checked)} />attach photo</label>
          <label className="row gap small"><input type="checkbox" checked={cfg.mask_plates} onChange={(e) => set('mask_plates', e.target.checked)} />mask plate numbers</label>
          <label className="small">Don't repeat the same plate for
            <input type="number" min="0" max="3600" value={cfg.quiet_seconds} onChange={(e) => set('quiet_seconds', Number(e.target.value))} style={{ width: 80, marginLeft: 6 }} /> s</label>
        </div>
        <div className="warn-banner small" style={{ marginTop: 10 }}>Alerts sent to Telegram leave this computer (plate, photo, camera). Use “mask plate numbers” / no photo if your policy requires it.</div>
        <div className="row gap" style={{ marginTop: 12 }}>
          <button className="primary" disabled={!!busy} onClick={() => act('save', async () => { const c = await api.saveTelegram({ ...cfg, token }); setCfg(c); setToken(c.token); toast({ severity: 'info', title: 'Telegram settings saved' }) })}>{busy === 'save' ? 'Saving…' : 'Save'}</button>
          <button disabled={!!busy || !cfg.has_token} onClick={() => act('test', async () => { const r = await api.telegramTest(); toast({ severity: r.errors.length ? 'medium' : 'info', title: `Test sent to ${r.sent} chat(s)`, text: r.errors.join('; ') }) })}>{busy === 'test' ? '…' : 'Send test'}</button>
          {cfg.status?.last_ts && <span className="muted small">Last alert sent {ago(cfg.status.last_ts)}{cfg.status.error ? ` — error: ${cfg.status.error}` : ''}</span>}
        </div>
      </Card>

      <Card title="Local AI model (for Ask)">
        {ai?.available ? <div className="ok-text">✓ Running: {ai.model} at {ai.url}</div> : (
          <div className="small">
            <p>{ai?.running ? <>Ollama is running, but the model <b>{ai.model}</b> isn't installed.</> : <>Ollama is not running — Ask uses the built-in parser, which handles common questions.</>}</p>
            <ol className="steps">
              <li>Install Ollama from <span className="mono">ollama.com</span> (Windows installer).</li>
              <li>In a terminal run <span className="mono">ollama pull {ai?.model || 'qwen2.5:3b'}</span> (about 2 GB, one time).</li>
              <li>Come back here — no restart needed. Everything stays on this computer.</li>
            </ol>
          </div>)}
        {ai?.installed?.length > 0 && <div className="muted xs">Installed models: {ai.installed.join(', ')}</div>}
      </Card>
    </div>
  )
}
