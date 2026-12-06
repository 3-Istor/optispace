import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { busySpans, fmtDuration, fmtTime, freeRanges, fromParis, pickStart, toParis } from '../time.js'
import { Icon, ICONS } from '../ui/Icon.jsx'
import { Loader } from '../ui/Loader.jsx'

const HOUR = 3600000

// The user's own busy spans ([startMs, endMs]) from the linked calendar; silent on failure, the overlay is a hint.
export const fetchBusy = (from, to) => api.get(`/me/calendar/busy?from=${encodeURIComponent(new Date(from).toISOString())}&to=${encodeURIComponent(new Date(to).toISOString())}`)
  .then((r) => r.map((x) => [Date.parse(x.start), Date.parse(x.end)])).catch(() => [])

// Busy spans are drawn as hatched ink blocks without text under the taken ones; they change neither free ranges nor clicks.
const mineTitle = ([a, b]) => `Vous êtes occupé de ${fmtTime(a)} à ${fmtTime(b)}`
const taken = (spans) => spans.length ? `Pris ${spans.map(([a, b]) => `de ${fmtTime(a)} à ${fmtTime(b)}`).join(', ')}` : 'Aucune réservation ce jour'

// Day window of the strips: 8 h to 19 h, widened to whole hours when the slot goes beyond.
export function dayWindow(day, start, end) {
  return [Math.min(+fromParis(day, '08:00'), Math.floor(start / HOUR) * HOUR), Math.max(+fromParis(day, '19:00'), Math.ceil(end / HOUR) * HOUR)]
}

// Day strip of a space (wide screens): slate where it is taken, with the times when they fit, blue frame on the
// searched slot. A click on a free part picks that start; ranges come from freeRanges for the searched duration.
export function Strip({ spans, mine = [], loading, ranges, win: [from, to], start, end, onPick }) {
  const [hover, setHover] = useState(null)
  const pct = (t) => (Math.min(to, Math.max(from, t)) - from) / (to - from) * 100
  const box = (a, b) => ({ left: `${pct(a)}%`, width: `${pct(b) - pct(a)}%` })
  const at = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    return pickStart(ranges, from + (e.clientX - r.left) / r.width * (to - from), end - start)
  }
  const shown = spans.filter(([a, b]) => b > from && a < to)
  const ticks = []
  for (let t = from; t <= to; t += HOUR) {
    const h = Number(toParis(new Date(t)).time.slice(0, 2))
    if (h % 2 === 0) ticks.push([t, h])
  }
  return (
    <div className="tl">
      <div className={loading ? 'tl-b ld' : 'tl-b'} role="img" aria-label={taken(shown)} aria-busy={loading || undefined}
        style={{ cursor: hover === null ? 'default' : 'pointer' }}
        onPointerMove={(e) => setHover(at(e))} onPointerLeave={() => setHover(null)}
        onClick={(e) => { const t = at(e); if (t !== null && t !== start) onPick(t) }}>
        {mine.filter(([a, b]) => b > from && a < to).map((m) => (
          <i key={`m${m[0]}`} className={m[0] < end && m[1] > start ? 'me on' : 'me'} style={box(m[0], m[1])} title={mineTitle(m)} />
        ))}
        {shown.map(([a, b]) => {
          const w = pct(b) - pct(a)
          return <i key={a} style={box(a, b)} title={`Pris de ${fmtTime(a)} à ${fmtTime(b)}`}>{w > 14 ? `${fmtTime(a)}–${fmtTime(b)}` : w > 6 ? fmtTime(a) : ''}</i>
        })}
        <i className="sel" style={box(start, end)} />
        {hover !== null && hover !== start && <i className="hov" style={box(hover, hover + end - start)}>{fmtTime(hover)}</i>}
      </div>
      <div className="tl-x num" aria-hidden="true">
        {ticks.map(([t, h]) => <span key={t} style={t === to ? { right: 0 } : { left: `${pct(t)}%`, transform: t === from ? 'none' : undefined }}>{h} h</span>)}
      </div>
    </div>
  )
}

// Phones: the free ranges where the duration fits, as chips; the one holding the searched slot is pressed.
export function Slots({ ranges, start, end, onPick }) {
  if (!ranges.length) return <span className="slots muted">Plus de créneau libre ce jour pour cette durée</span>
  return (
    <div className="slots" role="group" aria-label="Créneaux libres">
      {ranges.map(([a, b]) => {
        const on = a <= start && end <= b
        return <button key={a} type="button" className="chip num" aria-pressed={on} onClick={() => on || onPick(a)}>{fmtTime(a)}–{fmtTime(b)}</button>
      })}
    </div>
  )
}

const addDays = (date, n) => new Date(Date.parse(`${date}T12:00:00Z`) + n * 864e5).toISOString().slice(0, 10)
const mondayOf = (date) => addDays(date, -((new Date(`${date}T12:00:00Z`).getUTCDay() + 6) % 7))
const noon = (date) => new Date(`${date}T12:00:00Z`)
const dayHead = new Intl.DateTimeFormat('fr-FR', { timeZone: 'UTC', weekday: 'short', day: 'numeric' })
const weekHead = new Intl.DateTimeFormat('fr-FR', { timeZone: 'UTC', day: 'numeric', month: 'short' })

// Week of one space, Monday to Friday 8 h to 19 h, in a modal: a click on a free part picks that day and start.
// ponytail: one GET per day and no weekend; a week route and Saturday/Sunday when a company needs them.
export function Week({ space, date, start, dur, linked, onPick, onClose }) {
  const ref = useRef(null)
  const [monday, setMonday] = useState(() => mondayOf(date))
  const [days, setDays] = useState(null)
  const [mine, setMine] = useState([])
  const [hover, setHover] = useState(null) // [day, start]
  const ms = dur * 60000
  const dates = [0, 1, 2, 3, 4].map((n) => addDays(monday, n))
  useEffect(() => { ref.current.showModal() }, [])
  useEffect(() => {
    let live = true
    setDays(null)
    Promise.all(dates.map((d) => api.get(`/spaces/${space.id}?date=${d}`).then((r) => busySpans(r.reservations)).catch(() => null)))
      .then((r) => live && setDays(r))
    // From today at the earliest: past days are greyed, and the backend cache only covers today onward.
    const from = Math.max(+fromParis(dates[0], '00:00'), +fromParis(toParis(new Date()).date, '00:00'))
    const to = +fromParis(addDays(monday, 5), '00:00')
    if (linked && from < to) fetchBusy(from, to).then((r) => live && setMine(r))
    else setMine([])
    return () => { live = false }
  }, [space.id, monday, linked])

  const col = (d, i) => {
    const from = +fromParis(d, '08:00')
    const to = +fromParis(d, '19:00')
    const spans = days[i]
    const ranges = spans ? freeRanges(spans, Math.max(from, Date.now()), to, ms) : []
    const pct = (t) => (Math.min(to, Math.max(from, t)) - from) / (to - from) * 100
    const box = (a, b) => ({ top: `${pct(a)}%`, height: `${pct(b) - pct(a)}%` })
    const at = (e) => {
      const r = e.currentTarget.getBoundingClientRect()
      return pickStart(ranges, from + (e.clientY - r.top) / r.height * (to - from), ms)
    }
    const past = Math.min(to, Math.max(from, Date.now()))
    return (
      <div key={d} className="wk-d">
        <span className="wk-h">{dayHead.format(noon(d))}</span>
        <div className="wk-b" role="img" aria-label={spans ? taken(spans) : 'Indisponible'}
          onPointerMove={(e) => { const t = at(e); setHover(t === null ? null : [d, t]) }} onPointerLeave={() => setHover(null)}
          onClick={(e) => { const t = at(e); if (t !== null) onPick(d, t) }}>
          {past > from && <i className="wk-past" style={box(from, past)} />}
          {mine.filter(([a, b]) => b > from && a < to).map((m) => (
            <i key={`m${m[0]}`} className="me" style={box(m[0], m[1])} title={mineTitle(m)} />
          ))}
          {spans?.map(([a, b]) => <i key={a} className="wk-busy" style={box(a, b)}>{pct(b) - pct(a) > 9 ? `${fmtTime(a)}–${fmtTime(b)}` : ''}</i>)}
          {d === date && <i className="sel" style={box(start, start + ms)} />}
          {hover?.[0] === d && <i className="hov" style={box(hover[1], hover[1] + ms)}>{fmtTime(hover[1])}</i>}
        </div>
      </div>
    )
  }

  return (
    <dialog ref={ref} className="modal wk" aria-labelledby="wk-t" onClose={onClose}>
      <div className="wk-top">
        <h2 id="wk-t" style={{ fontSize: 18 }}>{space.name} <span className="muted" style={{ fontSize: 14 }}>· semaine du {weekHead.format(noon(monday))}</span></h2>
        <span style={{ display: 'flex', gap: 4 }}>
          <button type="button" className="step" aria-label="Semaine précédente" disabled={monday <= mondayOf(toParis(new Date()).date)} onClick={() => setMonday(addDays(monday, -7))}>‹</button>
          <button type="button" className="step" aria-label="Semaine suivante" onClick={() => setMonday(addDays(monday, 7))}>›</button>
          <button type="button" className="step" aria-label="Fermer" onClick={() => ref.current.close()}><Icon d={ICONS.close} size={14} /></button>
        </span>
      </div>
      <p className="muted" style={{ fontSize: 13, margin: '4px 0 12px' }}>Touchez un moment libre pour y placer {fmtDuration(dur)}.</p>
      {days ? (
        <div className="wk-g">
          <div className="wk-ax num" aria-hidden="true">{[8, 10, 12, 14, 16, 18].map((h) => <span key={h} style={{ top: `${(h - 8) / 11 * 100}%` }}>{h} h</span>)}</div>
          {dates.map(col)}
        </div>
      ) : <Loader label="Chargement de la semaine" />}
      {linked && (
        <div className="wk-lg muted">
          <span><i className="wk-busy" />Salle prise</span>
          <span><i className="me" />Mon agenda : occupé</span>
        </div>
      )}
    </dialog>
  )
}
