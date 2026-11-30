import { useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { errorText } from '../../messages.js'
import { fromParis, toParis } from '../../time.js'
import { Button } from '../../ui/Button.jsx'
import { Icon, ICONS } from '../../ui/Icon.jsx'
import { RequestWait } from '../../ui/RequestWait.jsx'
import { ReportResults } from './ReportResults.jsx'
import { ReportDecisions, ReportHistory } from './ReportHistory.jsx'
import './usageReport.css'

const shiftDate = (date, days) => new Date(Date.parse(date) + days * 864e5).toISOString().slice(0, 10)
const queryFor = (filters) => {
  const query = new URLSearchParams({
    from: fromParis(filters.from, '00:00').toISOString(),
    to: fromParis(shiftDate(filters.to, 1), '00:00').toISOString(),
    start_hour: filters.start, end_hour: filters.end, weekdays_only: filters.weekdays,
  })
  if (filters.space) query.set('space_id', filters.space)
  return '/reports/usage?' + query
}

export function UsageReport({ spaces }) {
  const today = toParis(new Date()).date
  const [filters, setFilters] = useState({ from: shiftDate(today, -28), to: shiftDate(today, -1), start: 9, end: 18, weekdays: true, space: '' })
  const [report, setReport] = useState(null)
  const [generatedFilters, setGeneratedFilters] = useState(null)
  const [busy, setBusy] = useState('overview')
  const [error, setError] = useState(null)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [historyRevision, setHistoryRevision] = useState(0)
  const resultsHeading = useRef(null)
  const focusResults = useRef(false)
  const request = useRef(null)
  const rooms = spaces.filter((space) => space.type === 'meeting_room' && space.is_active !== false)
  const periodDays = filters.from && filters.to ? (Date.parse(filters.to) - Date.parse(filters.from)) / 864e5 + 1 : 0
  const valid = periodDays >= 1 && periodDays <= 93 && filters.to < today && filters.start < filters.end
  const dirty = report && Object.keys(filters).some((key) => filters[key] !== generatedFilters[key])

  // One factual read on entry, never an automatic provider call or PDF render.
  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()
    request.current = controller
    api.get(queryFor(filters), { signal: controller.signal, timeoutMs: 60000 }).then((next) => {
      if (!cancelled && request.current === controller) { setReport(next); setGeneratedFilters({ ...filters }) }
    }).catch((failure) => { if (!cancelled && request.current === controller) setError(failure) })
      .finally(() => { if (!cancelled && request.current === controller) setBusy(null) })
    return () => { cancelled = true; controller.abort(); request.current?.abort() }
  }, [])

  useEffect(() => {
    if (report && focusResults.current) {
      resultsHeading.current?.focus({ preventScroll: true })
      resultsHeading.current?.closest('.report-result-header')?.scrollIntoView({ block: 'start', behavior: 'instant' })
      focusResults.current = false
    }
  }, [report])

  function update(key, next) {
    setFilters((current) => ({ ...current, [key]: next }))
    setError(null)
  }

  async function load(kind, event) {
    event?.preventDefault()
    if (!valid || busy) return
    setBusy(kind)
    setError(null)
    const controller = new AbortController()
    request.current = controller
    try {
      const options = { signal: controller.signal, timeoutMs: kind === 'report' ? 180000 : 60000 }
      const next = kind === 'report'
        ? await api.post(queryFor(filters), undefined, false, options)
        : await api.get(queryFor(filters), options)
      if (controller.signal.aborted) return
      setGeneratedFilters({ ...filters })
      focusResults.current = true
      setReport(next)
      if (kind === 'report') setHistoryRevision((value) => value + 1)
    } catch (failure) { if (request.current === controller) setError(failure) }
    finally { if (request.current === controller) setBusy(null) }
  }

  function openSaved(next) {
    request.current?.abort()
    request.current = null
    setBusy(null)
    const savedFilters = { from: toParis(new Date(next.period.from)).date,
      to: toParis(new Date(Date.parse(next.period.to) - 1)).date,
      start: next.schedule.start_hour, end: next.schedule.end_hour, weekdays: next.schedule.weekdays_only,
      space: next.rooms.length === 1 ? next.rooms[0].id : '' }
    setFilters(savedFilters)
    setGeneratedFilters(savedFilters)
    setError(null)
    focusResults.current = true
    setReport(next)
  }

  return <><section className="card rows usage-report" aria-labelledby="report-heading" aria-busy={Boolean(busy)}>
    <header className="report-header">
      <div className="report-heading-copy">
        <p className="report-eyebrow"><Icon d={ICONS.dashboard} size={16} />Analyse des espaces</p>
        <h2 id="report-heading">L’usage de vos salles, en clair.</h2>
        <p className="report-description">Comparez vos salles, explorez leurs usages et identifiez les actions utiles.</p>
      </div>
      <div className="report-hero-detail"><strong>{rooms.length}</strong><span>salle{rooms.length > 1 ? 's' : ''}<br />en service</span></div>
    </header>
    <form id="report-filters" onSubmit={(event) => load('overview', event)} className="report-filters">
      <fieldset disabled={Boolean(busy)}>
        <legend className="sr-only">Périmètre du rapport</legend>
        <div className="report-toolbar"><div className="report-presets" role="group" aria-label="Périodes rapides">
          {[7, 28, 90].map((days) => <button key={days} type="button"
            aria-pressed={filters.from === shiftDate(today, -days) && filters.to === shiftDate(today, -1)}
            onClick={() => { update('from', shiftDate(today, -days)); update('to', shiftDate(today, -1)) }}>{days} jours</button>)}
        </div>
          <Button aria-expanded={filtersOpen} aria-controls="report-advanced-filters" onClick={() => setFiltersOpen(!filtersOpen)}><Icon d={ICONS.settings} />Périmètre et horaires</Button>
          <Button type="submit" disabled={!valid || !rooms.length} busy={busy === 'overview'}>Actualiser</Button>
          <Button variant="p" onClick={(event) => load('report', event)} busy={busy === 'report'} disabled={!valid || !rooms.length}>
            <Icon d={ICONS.dashboard} />{busy === 'report' ? 'Préparation du rapport…' : 'Générer le rapport IA'}
          </Button>
        </div>
        <div id="report-advanced-filters" hidden={!filtersOpen}>
        <div className="report-filter-main">
          <label className="field report-room-filter">Périmètre
            <select className="input" aria-label="Salles du rapport" value={filters.space} onChange={(event) => update('space', event.target.value)}>
              <option value="">Toutes les salles de réunion</option>
              {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
            </select>
          </label>
          <label className="field">Du<input className="input" type="date" required max={filters.to} value={filters.from} onChange={(event) => update('from', event.target.value)} /></label>
          <label className="field">Au inclus<input className="input" type="date" required min={filters.from} max={shiftDate(today, -1)} value={filters.to} onChange={(event) => update('to', event.target.value)} /></label>
        </div>
        <div className="report-controls-bottom">
          <details className="report-schedule">
            <summary><Icon d={ICONS.clock} />{filters.start} h–{filters.end} h · {filters.weekdays ? 'Lundi au vendredi' : 'Tous les jours'}<span>Adapter les horaires</span></summary>
            <div className="report-schedule-fields">
              <label className="field">De<select className="input" aria-label="Heure de début" value={filters.start} onChange={(event) => update('start', Number(event.target.value))}>
                {Array.from({ length: 24 }, (_, hour) => <option key={hour} value={hour}>{hour} h</option>)}
              </select></label>
              <label className="field">À<select className="input" aria-label="Heure de fin" value={filters.end} onChange={(event) => update('end', Number(event.target.value))}>
                {Array.from({ length: 24 }, (_, hour) => <option key={hour + 1} value={hour + 1}>{hour + 1} h</option>)}
              </select></label>
              <label className="report-weekdays"><input type="checkbox" checked={filters.weekdays} onChange={(event) => update('weekdays', event.target.checked)} />Lundi au vendredi</label>
            </div>
            <p className="report-help">De 1 à 93 jours terminés · horaires de Paris.</p>
          </details>
        </div>
        </div>
      </fieldset>
      {!valid && <p role="alert" className="report-error">Choisissez une période de 1 à 93 jours, terminée avant aujourd’hui, et une heure de fin après l’heure de début.</p>}
      {!rooms.length && <p className="report-help">Aucune salle de réunion active à analyser.</p>}
    </form>
    {error && <p role="alert" className="report-error report-message">{error.code === 'INVALID_REPORT_PERIOD' ? 'Choisissez une période de 1 à 93 jours et une plage horaire valide.' : errorText(error)}{report && ' Le dernier résultat reste disponible ci-dessous.'}</p>}
    {dirty && <p role="status" className="report-notice report-message">Filtres modifiés. Actualisez les indicateurs ou générez un rapport pour les appliquer. Le résultat affiché et son éventuel PDF conservent leur période d’origine.</p>}
    {busy && <RequestWait key={busy} report={busy === 'report'} onCancel={() => request.current?.abort()} />}
    {report && <ReportResults key={`result-${report.report_id ?? report.data_revision}`} report={report} headingRef={resultsHeading}
      retry={!dirty && valid && !busy ? (event) => load('report', event) : null} />}
    {report?.report_id && <ReportDecisions key={`decisions-${report.report_id}`} report={report} />}
  </section><ReportHistory revision={historyRevision} onOpen={openSaved} /></>
}
