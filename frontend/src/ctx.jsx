import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { beep } from './utils.js'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

export const RANK = { viewer: 1, operator: 2, admin: 3 }

export function AppProvider({ children }) {
  const [apiStatus, setApiStatus] = useState('checking')
  const [user, setUser] = useState(undefined)            // undefined = loading, null = logged out
  const [needsSetup, setNeedsSetup] = useState(false)
  const can = useCallback((role) => !!user && RANK[user.role] >= RANK[role], [user])
  const loadUser = useCallback(() => api.authState().then((s) => { setNeedsSetup(s.needs_setup); setUser(s.user) })
    .catch(() => setUser(null)), [])
  useEffect(() => { loadUser() }, [loadUser])
  useEffect(() => {
    const out = () => setUser(null)
    window.addEventListener('anpr:logged-out', out); return () => window.removeEventListener('anpr:logged-out', out)
  }, [])
  const logout = async () => { try { await api.logout() } catch {} setToasts([]); setUser(null); setVehicle(null) }
  const [vehicle, setVehicle] = useState(null)           // plate shown in the side drawer
  const [toasts, setToasts] = useState([])
  const [unack, setUnack] = useState(0)
  const [tick, setTick] = useState(0)                    // bump to make pages reload data
  const [sound, setSound] = useState(true)
  const lastAlert = useRef(null)
  const soundRef = useRef(sound); soundRef.current = sound

  const toast = useCallback((t) => {
    const id = Math.random().toString(36).slice(2)
    setToasts((x) => [...x, { id, ...t }].slice(-5))
    setTimeout(() => setToasts((x) => x.filter((y) => y.id !== id)), t.severity === 'high' ? 15000 : 7000)
  }, [])
  const dismiss = (id) => setToasts((x) => x.filter((y) => y.id !== id))
  const refresh = useCallback(() => setTick((t) => t + 1), [])

  // API health
  useEffect(() => {
    const check = () => api.health().then(() => setApiStatus('online')).catch(() => setApiStatus('offline'))
    check(); const t = setInterval(check, 10000); return () => clearInterval(t)
  }, [])

  // a different person signed in: never show them the previous user's pop-ups (privacy)
  useEffect(() => { setToasts([]) }, [user?.id])

  // poll for new alerts -> toast + sound (only while logged in)
  useEffect(() => {
    if (!user) return
    lastAlert.current = null
    let stop = false
    async function poll() {
      try {
        const first = lastAlert.current === null
        const r = await api.alerts({ since_id: lastAlert.current || 0, limit: 50 })
        setUnack(r.unacknowledged)
        if (r.items.length) {
          const maxId = Math.max(...r.items.map((a) => a.id))
          if (!first) {
            r.items.slice().reverse().forEach((a) => {
              if (a.severity === 'info') return
              toast({ severity: a.severity, title: a.kind === 'exact' ? `${(a.category || '').toUpperCase()} VEHICLE` : a.kind === 'possible' ? 'Possible watchlist match' : a.kind === 'speed' ? 'OVER-SPEED' : 'Frequent vehicle', text: a.message, plate: a.plate })
            })
            const worst = r.items.some((a) => a.severity === 'high') ? 'high' : r.items.some((a) => a.severity === 'medium') ? 'medium' : null
            if (worst && soundRef.current) beep(worst)
            setTick((t) => t + 1)
          }
          lastAlert.current = Math.max(lastAlert.current || 0, maxId)
        } else if (first) lastAlert.current = 0
      } catch {}
      if (!stop) setTimeout(poll, 4000)
    }
    poll(); return () => { stop = true }
  }, [toast, user])

  return (
    <Ctx.Provider value={{ apiStatus, user, setUser, needsSetup, loadUser, can, logout, vehicle, openVehicle: setVehicle, closeVehicle: () => setVehicle(null),
      toast, toasts, dismiss, unack, setUnack, tick, refresh, sound, setSound }}>
      {children}
    </Ctx.Provider>
  )
}
