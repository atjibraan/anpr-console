import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { useApp } from '../ctx.jsx'
import { Card, Plate, Empty } from '../components/ui.jsx'
import { BarSeries, HBars } from '../components/charts.jsx'
import { download, toCSV, stateName } from '../utils.js'

const EXAMPLES = [
  'Which Karnataka cars came after 10 pm this week?',
  'How many vehicles were seen today?',
  'Vehicles seen at both Gate 1 and Highway cam within 10 minutes',
  'Top 5 most frequent vehicles in the last 7 days',
  'Show stolen or wanted vehicles seen at night',
  'Busiest hour yesterday',
  'Plates by state this month',
  'Plates that need review from videos',
]
const PLATE_COLS = new Set(['Plate'])

export default function Ask() {
  const [q, setQ] = useState(''), [busy, setBusy] = useState(false), [err, setErr] = useState('')
  const [history, setHistory] = useState([]), [status, setStatus] = useState(null), [useLlm, setUseLlm] = useState(true)
  const inputRef = useRef()
  useEffect(() => { api.askStatus().then(setStatus).catch(() => {}) }, [])

  async function ask(question) {
    const text = (question ?? q).trim(); if (!text) return
    setBusy(true); setErr('')
    try {
      const res = await api.ask(text, useLlm)
      setHistory((h) => [res, ...h].slice(0, 20)); setQ('')
    } catch (e) { setErr(e.message) }
    setBusy(false); inputRef.current?.focus()
  }

  return (
    <div className="page">
      <div className="page-head">
        <div><h2>Ask</h2><div className="muted small">Ask about the vehicle log in plain English. The AI only builds a filter — it can't change any data.</div></div>
        <div className="ai-status">
          {status?.available
            ? <span className="pill ok">● Local AI: {status.model}</span>
            : <span className="pill" title={status?.running ? `Model ${status?.model} not installed — run: ollama pull ${status?.model}` : 'Install Ollama to enable the local AI model'}>○ Built-in parser{status?.running ? ` (run: ollama pull ${status.model})` : ''}</span>}
          {status?.available && <label className="row gap small"><input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />use AI model</label>}
        </div>
      </div>
      <Card>
        <form className="ask-bar" onSubmit={(e) => { e.preventDefault(); ask() }}>
          <span className="ask-icon">✦</span>
          <input ref={inputRef} autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Which Karnataka cars came after 10 pm this week?" maxLength={500} />
          <button className="primary" disabled={busy || !q.trim()}>{busy ? 'Thinking…' : 'Ask'}</button>
        </form>
        <div className="examples">{EXAMPLES.map((e) => <button key={e} className="chip" onClick={() => ask(e)} disabled={busy}>{e}</button>)}</div>
        {err && <div className="error" style={{ marginTop: 10 }}>{err}</div>}
      </Card>
      {history.length === 0 && !busy && <Card><Empty icon="✦" title="Ask your first question">Pick an example above or type your own.</Empty></Card>}
      {history.map((r, i) => <Answer key={history.length - i} r={r} onAsk={ask} />)}
    </div>
  )
}

function Answer({ r }) {
  const plateIdx = r.columns.findIndex((c) => PLATE_COLS.has(c))
  const stateIdx = r.columns.indexOf('State')
  return (
    <Card className="answer">
      <div className="answer-q">“{r.question}”</div>
      <div className="answer-a">{r.answer}</div>
      <div className="understood">
        <span className="muted xs">Understood as:</span>
        <span className="tag">{r.intent.replace('_', ' ')}</span>
        {r.understood.length ? r.understood.map((u) => <span key={u} className="tag">{u}</span>) : <span className="tag">all sightings</span>}
        <span className="muted xs">· {r.engine === 'llm' ? `local AI (${r.model})` : 'built-in parser'}</span>
        {r.note && <span className="muted xs">· {r.note}</span>}
      </div>
      {r.chart && (r.chart.horizontal
        ? <HBars rows={r.chart.labels.map((l, k) => [r.intent === 'by_state' ? stateName(l) : l, r.chart.values[k], l])} />
        : <BarSeries values={r.chart.values} labels={r.chart.labels} height={130} />)}
      {r.rows.length > 0 && (
        <>
          <table className="table compact">
            <thead><tr>{r.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>{r.rows.map((row, k) => (
              <tr key={k}>{row.map((v, j) => <td key={j}>{j === plateIdx ? <Plate text={v} size="sm" /> : j === stateIdx ? stateName(v) : String(v)}</td>)}</tr>
            ))}</tbody>
          </table>
          <div className="row between" style={{ marginTop: 8 }}>
            <span className="muted xs">{r.total > r.rows.length ? `Showing ${r.rows.length} of ${r.total}` : `${r.rows.length} row(s)`}</span>
            <button className="small-btn" onClick={() => download('answer.csv', toCSV(r.rows.map((row) => Object.fromEntries(r.columns.map((c, j) => [c, row[j]])))), 'text/csv')}>Export CSV</button>
          </div>
        </>
      )}
    </Card>
  )
}
