import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { errorText, floorLabel, SPACE_STATES, SPACE_TYPES } from '../messages.js'
import { useRoute } from '../router.jsx'
import { BUSY_WINDOW, PAST_MS, SLOT_MIN, busySpans, ceilTime, fmtDuration, fmtLongDay, fmtTime, freeRanges, freeUntil, fromParis, inWindow, nextFree, nextSlot, overlapping, toParis } from '../time.js'
import { usePolling } from '../usePolling.js'
import { Button } from '../ui/Button.jsx'
import { ConfirmDialog } from '../ui/ConfirmDialog.jsx'
import { EmptyState } from '../ui/EmptyState.jsx'
import { Icon, ICONS } from '../ui/Icon.jsx'
import { Loader } from '../ui/Loader.jsx'
import { Roll, Seg, Tick } from '../ui/motion.jsx'
import { PageHeader } from '../ui/Shell.jsx'
import { StatusBadge } from '../ui/StatusBadge.jsx'
import { toast } from '../ui/Toast.jsx'
import { SpeechRecognition, VoiceDialog } from '../ui/Voice.jsx'
import { dayWindow, fetchBusy, Slots, Strip, Week } from './Slots.jsx'

// Spec §3 type defaults as [min, max, initial] minutes, used until /spaces gives each space's
// effective min/max (employees cannot read /settings). The server still judges: 422 INVALID_SLOT.
const DURATIONS = { meeting_room: [30, 180, 60], individual_booth: [15, 60, 30] }
const CAPACITIES = [[0, 'Tous'], [4, '4+'], [8, '8+'], [12, '12+']]
const HOUR = 3600000
const SOON = 30 * 60000 // a slot starting within this shows the space's live state

// A SPACE_AVAILABLE notification links here with type, start_at and end_at.
function initialCriteria(query) {
  const type = SPACE_TYPES[query.get('type')] ? query.get('type') : 'meeting_room'
  const [lo, hi, dflt] = DURATIONS[type]
  const from = new Date(query.get('start_at'))
  const start = from > nextSlot() ? nextSlot(from) : nextSlot()
  const asked = Math.round((new Date(query.get('end_at')) - start) / 300000) * 5
  const { date, time } = toParis(start)
  return { type, date, time, dur: asked > 0 ? Math.min(hi, Math.max(lo, asked)) : dflt, cap: 0, floor: '', eq: [] }
}

export function Reserve({ me }) {
  const { query } = useRoute()
  const [c, setC] = useState(() => initialCriteria(query))
  const [booked, setBooked] = useState([]) // ids booked here for the current criteria
  const [alertSet, setAlertSet] = useState(false)
  const [busyId, setBusyId] = useState(null)
  const [pending, setPending] = useState(null) // space awaiting the booking confirmation
  const [week, setWeek] = useState(null) // space whose week is open
  const [filtersOpen, setFiltersOpen] = useState(false) // phones fold floor, capacity and equipment

  const [text, setText] = useState('')
  const [asking, setAsking] = useState(false)
  const [heard, setHeard] = useState(null) // what the last sentence was understood as
  const [listening, setListening] = useState(false)

  const typeRef = useRef(null) // latest type, to drop an answer that arrives after a type switch

  const set = (patch) => {
    setC((prev) => ({ ...prev, ...patch }))
    setBooked([])
    setAlertSet(false)
  }

  typeRef.current = c.type
  const start = c.date && c.time ? fromParis(c.date, ceilTime(c.time)) : new Date(NaN)
  const startAt = isNaN(start) ? null : start.toISOString()
  const endAt = startAt && new Date(+start + c.dur * 60000).toISOString()
  const eqKey = c.eq.join('|')
  const linked = !!me?.calendar?.source_linked
  // The user's busy spans over 8 days from weekFrom (null while loading), fetched again only when the day leaves them.
  const day0 = c.date ? +fromParis(c.date, '00:00') : NaN
  const [weekFrom, setWeekFrom] = useState(day0)
  if (day0 >= 0 && !inWindow(weekFrom, day0)) setWeekFrom(day0)
  const [mine, setMine] = useState(null)
  useEffect(() => {
    let live = true
    setMine(null)
    if (linked && weekFrom >= 0) fetchBusy(weekFrom, weekFrom + BUSY_WINDOW).then((r) => live && setMine(r))
    return () => { live = false }
  }, [linked, weekFrom])

  const load = useCallback(async () => {
    if (!startAt) return null
    const q = new URLSearchParams({ start_at: startAt, end_at: endAt, type: c.type })
    if (c.cap) q.set('min_capacity', c.cap)
    if (c.floor !== '') q.set('floor', c.floor)
    c.eq.forEach((e) => q.append('equipment', e))
    // /spaces gives every space with its live state; /availability says which are free on the slot.
    const [all, free] = await Promise.all([api.get(`/spaces?type=${c.type}`), api.get(`/spaces/availability?${q}`)])
    const spaces = all.filter((s) => s.is_active !== false)
    // ponytail: one request per space for its day's reservations; a batch route when a company has dozens of spaces.
    const days = await Promise.all(spaces.map((s) => api.get(`/spaces/${s.id}?date=${c.date}`).catch(() => null)))
    const busy = Object.fromEntries(spaces.map((s, i) => [s.id, busySpans(days[i]?.reservations ?? [])]))
    return { spaces, freeIds: new Set(free.map((s) => s.id)), busy }
  }, [startAt, endAt, c.date, c.type, c.cap, c.floor, eqKey])
  const { data, error, refresh } = usePolling(load, 5000)

  // The type filter also hides the previous type's spaces until the new fetch lands.
  const spaces = (data?.spaces ?? []).filter((s) => s.type === c.type)
  const floors = [...new Set(spaces.map((s) => s.floor))].sort((a, b) => a - b)
  const equipment = [...new Set([...spaces.flatMap((s) => s.equipment ?? []), ...c.eq])].sort()
  const bounds = (s) => [s.min_duration_min ?? DURATIONS[c.type][0], s.max_duration_min ?? DURATIONS[c.type][1]]
  // Stepper range: widest effective bounds among the type's spaces (spec defaults before they load).
  const ranges = spaces.length ? spaces.map(bounds) : [DURATIONS[c.type]]
  const lo = Math.min(...ranges.map((r) => r[0]))
  const hi = Math.max(...ranges.map((r) => r[1]))
  useEffect(() => {
    if (c.dur < lo || c.dur > hi) setC((p) => ({ ...p, dur: Math.min(hi, Math.max(lo, p.dur)) }))
  }, [c.dur, lo, hi])
  const fits = (s) => c.dur >= bounds(s)[0] && c.dur <= bounds(s)[1]
  const isFree = (s) => booked.includes(s.id) || (data?.freeIds.has(s.id) && fits(s))
  const hit = (s) => s.capacity >= c.cap && (c.floor === '' || s.floor === Number(c.floor)) && c.eq.every((e) => s.equipment?.includes(e))
  const freeCount = spaces.filter((s) => hit(s) && isFree(s)).length
  const nFilters = (c.cap ? 1 : 0) + (c.floor === '' ? 0 : 1) + c.eq.length
  // Free spaces first, then the ones taken on the slot.
  const listed = [...spaces].sort((a, b) => isFree(b) - isFree(a) || a.name.localeCompare(b.name, 'fr'))

  // Free-text search: one patch from the model's criteria; nulls leave the criteria as they are.
  // `live` (voice) turns false when the user cancelled: the answer is then dropped.
  async function ask(sentence, live = () => true) {
    setAsking(true)
    const asked = c.type
    try {
      const r = await api.post('/ai/search', { text: sentence.trim() })
      if (typeRef.current !== asked || !live()) return
      const type = r.type ?? c.type
      const patch = r.type && r.type !== c.type ? { type, dur: DURATIONS[type][2], cap: 0, floor: '', eq: [] } : {}
      const said = []
      if (r.type) said.push(SPACE_TYPES[type])
      if (r.capacity && type === 'meeting_room') { patch.cap = r.capacity; said.push(`${r.capacity}+ personnes`) }
      if (r.equipment.length) { patch.eq = r.equipment; said.push(r.equipment.join(' · ')) }
      const today = toParis(new Date()).date
      const past = !!r.date && r.date < today // a past date drops its time too
      const date = r.date && !past ? r.date : null
      const time = r.time && !past ? ceilTime(r.time) : null
      if (date) patch.date = date
      if (time) patch.time = time
      if (date || time) said.push([date && fmtLongDay(fromParis(date, '12:00').toISOString()), time && time.replace(/^0/, '').replace(':', ' h ').replace(/ h 00$/, ' h')].filter(Boolean).join(' à '))
      if (r.duration_min) {
        const [dlo, dhi] = type === c.type ? [lo, hi] : DURATIONS[type] // same bounds as the stepper
        patch.dur = Math.min(dhi, Math.max(dlo, Math.round(r.duration_min / 5) * 5))
        said.push(`pendant ${fmtDuration(patch.dur)}`)
      }
      set(patch)
      if (patch.cap || patch.eq?.length) setFiltersOpen(true)
      setHeard({ said, unmatched: past ? [...r.unmatched, 'date passée'] : r.unmatched })
    } catch (err) {
      if (live()) toast(errorText(err), 'err')
    } finally {
      setAsking(false)
    }
  }

  async function heardText(spoken, live) {
    setText(spoken)
    await ask(spoken, live)
  }

  async function book() {
    const s = pending
    setBusyId(s.id)
    try {
      await api.post('/reservations', { space_id: s.id, start_at: startAt, end_at: endAt })
      setBooked((b) => [...b, s.id])
      toast(`${s.name} réservée de ${fmtTime(startAt)} à ${fmtTime(endAt)}. Votre présence sera détectée automatiquement.`)
    } catch (e) {
      toast(errorText(e), 'err')
    }
    setPending(null)
    setBusyId(null)
    refresh()
  }

  async function createAlert() {
    try {
      const { status } = await api.post('/alerts', {
        start_at: startAt, end_at: endAt, space_type: c.type, min_capacity: c.cap || 1,
        floor: c.floor === '' ? null : Number(c.floor), equipment: c.eq,
      }, true)
      setAlertSet(true)
      // 200: the same alert was already active.
      toast(status === 201 ? 'Alerte activée. Vous serez prévenu si un espace correspondant se libère.' : 'Cette alerte est déjà active.')
    } catch (e) {
      toast(errorText(e), 'err')
    }
  }

  let results
  if (!startAt) results = <EmptyState title="Choisissez un créneau">Indiquez une date et une heure de début.</EmptyState>
  else if (error) results = <EmptyState title="Recherche impossible">{errorText(error)}</EmptyState>
  else if (!data) results = <Loader label="Recherche des espaces libres" />
  else {
    const dayEnd = +fromParis(c.date, '00:00') + 24 * HOUR // the strips know this day only
    const soon = start - Date.now() < SOON
    const end = +start + c.dur * 60000
    const win = dayWindow(c.date, +start, end)
    const pick = (t) => set({ time: toParis(new Date(t)).time })
    const clash = overlapping(mine ?? [], +start, end) // a hint only: booking stays allowed
    // Strip on wide screens, chips on phones (CSS picks one); both offer only starts where the duration fits.
    const day = (s, spans) => {
      const ranges = freeRanges(spans, Math.max(win[0], Date.now() - PAST_MS), win[1], c.dur * 60000)
      return <>
        <Strip spans={spans} mine={mine ?? []} loading={linked && !mine} ranges={ranges} win={win} start={+start} end={end} onPick={pick} />
        <Slots ranges={ranges} start={+start} end={end} onPick={pick} />
      </>
    }
    const weekBtn = (s) => (
      <button type="button" className="step icon-btn" aria-label={`Semaine de ${s.name}`} title="Voir la semaine" onClick={() => setWeek(s)}>
        <Icon d={ICONS.calendar} size={16} />
      </button>
    )
    results = <>
      {freeCount ? (
        <span className="muted" role="status" style={{ fontSize: 13 }}>
          {freeCount} {freeCount > 1 ? 'espaces libres' : 'espace libre'} pour {fmtDuration(c.dur)}, de {fmtTime(startAt)} à {fmtTime(endAt)}
        </span>
      ) : (
        <EmptyState
          title="Aucun espace ne correspond"
          actions={<>
            <Button variant={alertSet ? 's' : 'p'} className={alertSet ? 'btn-ok' : ''} disabled={alertSet} onClick={createAlert}>
              {alertSet ? <><span className="swing lit"><Icon d={ICONS.bell} /></span>Alerte active</> : 'M’avertir si un espace se libère'}
            </Button>
            <Button onClick={() => set({ cap: 0, floor: '', eq: [] })}>Réinitialiser les critères</Button>
          </>}
        >
          Aucun espace libre ne répond à ces critères pour ce créneau. Nous pouvons vous prévenir dès qu’un espace correspondant se libère.
        </EmptyState>
      )}
      {/* One surface for the whole list. Spaces the criteria exclude stay mounted, folded and inert. */}
      {spaces.some(hit) && (
        <div className="card rows">
          {listed.map((s) => {
            const out = !hit(s)
            const spans = data.busy[s.id] ?? []
            const title = <><b>{s.name}</b> <span className="muted">· {floorLabel(s.floor)}</span></>
            if (!isFree(s)) {
              // Taken on the slot: one line, with the next start that fits the same duration that day.
              const [min, max] = bounds(s)
              const next = fits(s) ? nextFree(spans, +start, c.dur * 60000, dayEnd) : null
              const later = next > +start
              return (
                <div className={out ? 'fold gone' : 'fold'} inert={out} key={s.id}><div className="hl hl-2 room">
                  <span>{title} <span className="muted">· {!fits(s) ? `durée autorisée : ${fmtDuration(min)} à ${fmtDuration(max)}`
                    : later ? <>pris sur ce créneau, libre à partir de <span className="num">{fmtTime(next)}</span></>
                      : next === null ? 'pris sur ce créneau, plus de place ce jour pour cette durée' : 'pris sur ce créneau'}</span></span>
                  <span className="room-acts">
                    {later && <Button variant="g" className="wide-only" onClick={() => pick(next)}>Chercher à {fmtTime(next)}</Button>}
                    {weekBtn(s)}
                  </span>
                  {fits(s) && <div className="room-day">{day(s, spans)}</div>}
                </div></div>
              )
            }
            const mine = booked.includes(s.id)
            const until = freeUntil(spans, +start)
            // The dot is the live state when the slot is about to start, else the slot's: free.
            const state = soon ? s.space_state : 'free'
            const live = state === 'free' ? '' : ` · ${(SPACE_STATES[state] ?? SPACE_STATES.unknown)[0].toLowerCase()} en ce moment`
            return (
              <div className={out ? 'fold gone' : 'fold'} inert={out} key={s.id}><article className="hl room">
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
                  <h2 style={{ fontSize: 15, fontFamily: 'inherit', letterSpacing: 0 }}>{title}</h2>
                  <span className="muted" style={{ fontSize: 13 }}>
                    {c.type === 'meeting_room' && <>
                      <Icon d={ICONS.people} size={15} style={{ verticalAlign: -3, marginRight: 6 }} />{s.capacity}
                      <span className="sr-only"> places</span>{s.equipment?.length > 0 && ' · '}
                    </>}
                    {s.equipment?.join(' · ')}
                  </span>
                </div>
                <div className="room-day" style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0 }}>
                  {mine
                    ? <span className="st" style={{ whiteSpace: 'normal' }}>Réservée pour vous, de {fmtTime(startAt)} à {fmtTime(endAt)}</span>
                    : <StatusBadge state={state}>Libre jusqu’à {until ? fmtTime(until) : 'la fin de journée'}{live}</StatusBadge>}
                  {clash && <span className="tag warn" style={{ alignSelf: 'flex-start', whiteSpace: 'normal' }}>
                    Votre créneau chevauche votre agenda ({fmtTime(Math.max(clash[0], win[0]))} – {fmtTime(Math.min(clash[1], win[1]))})</span>}
                  {day(s, spans)}
                </div>
                <span className="room-acts">
                  {weekBtn(s)}
                  <Button variant={mine ? 's' : 'p'} className={mine ? 'btn-ok' : ''} disabled={mine} busy={busyId === s.id} style={{ minWidth: 104 }}
                    aria-label={mine ? undefined : `Réserver ${s.name}`} onClick={() => setPending(s)}>
                    {mine && <Tick />}{mine ? 'Réservée' : 'Réserver'}
                  </Button>
                </span>
              </article></div>
            )
          })}
        </div>
      )}
    </>
  }

  return (
    <>
      <PageHeader title="Réserver un espace">
        <Seg role="group" aria-label="Type d’espace">
          {Object.entries(SPACE_TYPES).map(([t, label]) => (
            <button key={t} type="button" disabled={asking} aria-pressed={c.type === t}
              onClick={() => set({ type: t, dur: DURATIONS[t][2], cap: 0, floor: '', eq: [] })}>{label}</button>
          ))}
        </Seg>
      </PageHeader>

      <section className="card crit" aria-label="Critères">
        <form className="ai-ask" onSubmit={(e) => { e.preventDefault(); ask(text) }}>
          <input className="input" aria-label="Recherche en langage courant" maxLength={300} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="Ex. une salle pour 3 avec un écran demain à 14 h" />
          {SpeechRecognition && (
            <button type="button" className="step icon-btn" aria-label="Chercher à la voix" title="Chercher à la voix" disabled={asking} onClick={() => setListening(true)}>
              <Icon d={ICONS.mic} size={18} />
            </button>
          )}
          <Button type="submit" variant="p" busy={asking} disabled={!text.trim()}>Chercher</Button>
          {heard && (
            <p className="muted" role="status">
              {!heard.said.length && !heard.unmatched.length && 'Rien compris : précisez le type, l’heure ou l’équipement.'}
              {heard.said.length > 0 && <>Compris : {heard.said.join(' · ')}</>}
              {heard.unmatched.length > 0 && <>{heard.said.length > 0 && <br />}Pas trouvé ici : {heard.unmatched.join(', ')}</>}
            </p>
          )}
        </form>
        <label className="field"><span className="lbl">Date</span>
          <input className="input" type="date" required min={toParis(new Date()).date} value={c.date} onChange={(e) => set({ date: e.target.value })} />
        </label>
        <label className="field"><span className="lbl">Début</span>
          <input className="input num" type="time" required step={SLOT_MIN * 60} value={c.time}
            onChange={(e) => set({ time: e.target.value })} onBlur={() => c.time && ceilTime(c.time) !== c.time && set({ time: ceilTime(c.time) })} />
        </label>
        <div className="field" role="group" aria-labelledby="dur-l">
          <span className="lbl" id="dur-l">Durée</span>
          <span style={{ display: 'flex', alignItems: 'center', gap: 8, height: 36 }}>
            <button type="button" className="step" aria-label="Réduire la durée" disabled={c.dur <= lo} onClick={() => set({ dur: c.dur - 5 })}>−</button>
            <Roll value={c.dur} className="num dur-v" aria-live="polite">{fmtDuration(c.dur)}</Roll>
            <button type="button" className="step" aria-label="Allonger la durée" disabled={c.dur >= hi} onClick={() => set({ dur: c.dur + 5 })}>+</button>
          </span>
        </div>
        <button type="button" className="btn btn-s filt-t" aria-expanded={filtersOpen} aria-controls="filt" onClick={() => setFiltersOpen(!filtersOpen)}>
          Filtres{nFilters > 0 && <span className="filt-n num">{nFilters}</span>}<span className="muted" style={{ marginLeft: 'auto' }}>{filtersOpen ? '▴' : '▾'}</span>
        </button>
        <div id="filt" className={filtersOpen ? 'filt open' : 'filt'}>
        <label className="field"><span className="lbl">Étage</span>
          <select className="input" value={c.floor} onChange={(e) => set({ floor: e.target.value })}>
            <option value="">Tous les étages</option>
            {floors.map((f) => <option key={f} value={f}>{floorLabel(f)}</option>)}
          </select>
        </label>
        {c.type === 'meeting_room' && (
          <div className="field" role="group" aria-labelledby="cap-l">
            <span className="lbl" id="cap-l">Participants</span>
            <Seg>
              {(CAPACITIES.some(([n]) => n === c.cap) ? CAPACITIES : [...CAPACITIES, [c.cap, `${c.cap}+`]].sort((a, b) => a[0] - b[0])).map(([n, label]) => (
                <button key={n} type="button" aria-pressed={c.cap === n} onClick={() => set({ cap: n })}>{label}</button>
              ))}
            </Seg>
          </div>
        )}
        {equipment.length > 0 && (
          <div role="group" aria-labelledby="eq-l" style={{ flexBasis: '100%', display: 'flex', flexWrap: 'wrap', gap: 6, paddingTop: 12, borderTop: '1px solid #EEF1F5' }}>
            <span className="lbl" id="eq-l" style={{ alignSelf: 'center', marginRight: 6 }}>Équipements</span>
            {equipment.map((e) => (
              <button key={e} type="button" className="chip" aria-pressed={c.eq.includes(e)}
                onClick={() => set({ eq: c.eq.includes(e) ? c.eq.filter((x) => x !== e) : [...c.eq, e] })}>{e}</button>
            ))}
          </div>
        )}
        </div>
      </section>

      {linked && <p className="muted cal-lg"><i />Mon agenda : occupé</p>}
      <section aria-label="Résultats" className="stack">{results}</section>

      {week && startAt && (
        <Week space={week} linked={linked} date={c.date} start={+start} dur={c.dur} onClose={() => setWeek(null)}
          onPick={(date, t) => { set({ date, time: toParis(new Date(t)).time }); setWeek(null) }} />
      )}

      {SpeechRecognition && <VoiceDialog open={listening} onText={heardText} onClose={() => setListening(false)} />}

      <ConfirmDialog open={!!pending} title="Réserver cet espace ?" confirmLabel="Confirmer la réservation" cancelLabel="Retour"
        busy={!!busyId} onConfirm={book} onCancel={() => setPending(null)}>
        {pending && startAt && (
          <dl className="summary">
            <dt>Espace</dt><dd>{pending.name} · {floorLabel(pending.floor)}</dd>
            <dt>Jour</dt><dd>{fmtLongDay(startAt)}</dd>
            <dt>Horaire</dt><dd className="num">{fmtTime(startAt)} à {fmtTime(endAt)}</dd>
            <dt>Durée</dt><dd>{fmtDuration(c.dur)}</dd>
          </dl>
        )}
      </ConfirmDialog>
    </>
  )
}
