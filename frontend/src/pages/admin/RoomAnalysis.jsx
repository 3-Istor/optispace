import { useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { errorText } from '../../messages.js'
import { fmtDuration, fmtLongDay, fmtTime } from '../../time.js'
import { Button } from '../../ui/Button.jsx'
import { RequestWait } from '../../ui/RequestWait.jsx'
import { ActionList } from './ReportResults.jsx'
import './usageReport.css'

const PERIODS = { today: 'Aujourd’hui', '7d': '7 jours', '30d': '30 jours' }
const SOURCES = { simulated: 'Données simulées', real: 'Données réelles', mixed: 'Données mixtes' }
const nf = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })
const pct = (value) => value == null ? 'Indisponible' : `${nf.format(value)} %`
const hours = Array.from({ length: 25 }, (_, index) => index)
const providerMessages = {
  not_requested: 'Les constats sont prêts. Le bouton demande à Groq d’approfondir la première priorité et de proposer des étapes de vérification adaptées.',
  not_configured: 'Groq n’est pas configuré sur le serveur. Les constats et les pistes OptiSpace restent disponibles.',
  unavailable: 'L’analyse Groq n’a pas été obtenue ou acceptée. Les constats et les pistes OptiSpace restent disponibles ; vous pouvez réessayer.',
}

function DaysToReview({ report }) {
  const kind = report.recommendations.find((action) => ['RESERVED_EMPTY', 'UNRESERVED'].includes(action.kind))?.kind
  if (!kind) return null
  const [field, label] = kind === 'RESERVED_EMPTY'
    ? ['reserved_empty_min', 'temps réservé observé vide'] : ['unreserved_min', 'usage sans réservation']
  const days = [...report.trend].filter((day) => day[field] > 0)
    .sort((a, b) => b[field] - a[field] || b.date.localeCompare(a.date)).slice(0, 3)
  if (!days.length) return null
  return <div className="room-analysis-days">
    <h3>Journées à examiner en premier</h3>
    <p className="muted">Les plus fortes durées de {label} sur les horaires choisis.</p>
    <ul>{days.map((day) => <li key={day.date}>
      <span>{new Date(`${day.date}T12:00:00Z`).toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Europe/Paris' })}</span>
      <strong className="num">{fmtDuration(day[field])}</strong>
    </li>)}</ul>
  </div>
}

export function RoomAnalysisContent({ report, period, onPeriodChange, headingRef }) {
  const totals = report.totals
  const status = report.summary.provider_status
  const authored = status === 'ready' && report.summary.mode === 'llm_assisted' && report.analysis
  const hasWindow = totals.period_min > 0
  const hasMeasures = totals.observed_min > 0
  const selected = new Set(report.recommendations.map((action) => action.id))
  const otherActions = report.eligible_actions.filter((action) => !selected.has(action.id))
  return <div className="room-analysis-result">
    <p className="room-analysis-period">
      Du {fmtLongDay(report.period.from).toLowerCase()} à {fmtTime(report.period.from)} au {fmtLongDay(report.period.to).toLowerCase()} à {fmtTime(report.period.to)}
      <span>{SOURCES[report.source_mode] ?? 'Source non renseignée'} · Chiffres calculés par OptiSpace</span>
    </p>
    {!hasMeasures ? <div role="status" className="room-analysis-empty">
      <h3 id="room-analysis-unavailable">{hasWindow ? 'Aucune mesure sur les horaires choisis' : 'Aucune plage dans les horaires choisis'}</h3>
      <p>{hasWindow ? 'Une absence de mesure ne signifie pas une salle vide. Choisissez une période avec des observations avant de demander une analyse.' : 'La période sélectionnée ne recoupe pas les jours et heures analysés. Adaptez les horaires ou élargissez la période.'}</p>
      {period !== '30d' && <Button onClick={() => onPeriodChange(period === 'today' ? '7d' : '30d')}>Consulter les {period === 'today' ? '7' : '30'} derniers jours</Button>}
    </div> : <>
      <dl className="room-analysis-metrics" aria-label="Indicateurs sur les horaires choisis">
        {[
          ['Réservé mais vide', pct(totals.reserved_empty_pct), `${fmtDuration(totals.reserved_empty_min)} sur ${fmtDuration(totals.reserved_observed_min)} réservées observables`],
          ['Usage sans réservation', pct(totals.unreserved_pct), `${fmtDuration(totals.unreserved_min)} sur ${fmtDuration(totals.occupied_min)} occupées`],
          ['Occupation mesurée', pct(totals.occupancy_pct), `${fmtDuration(totals.occupied_min)} sur ${fmtDuration(totals.observed_min)} mesurées`],
          ['Couverture des horaires', pct(totals.coverage_pct), `${fmtDuration(totals.unknown_min)} sans mesure sur ${fmtDuration(totals.period_min)} analysées`],
        ].map(([label, value, detail]) => <div key={label}><dt>{label}</dt><dd className="num">{value}</dd><dd>{detail}</dd></div>)}
      </dl>
      <p className="room-analysis-coverage">Les indicateurs ci-dessus portent uniquement sur les horaires choisis.
        {report.calendar_coverage && <> Sur la période entière, nuits et week-ends compris, la couverture du capteur est de {pct(report.calendar_coverage.coverage_pct)}.</>}
      </p>
      <div className="room-analysis-conclusion" aria-live="polite">
        <h3 ref={headingRef} tabIndex={-1}>{authored ? 'Analyse et étapes proposées par Groq' : report.recommendations.length ? 'Priorités repérées par OptiSpace' : 'Aucun écart déclenché par les critères actuels'}</h3>
        {authored ? <><p className="room-summary-text">{report.analysis.overview}</p>
          <p className="room-analysis-caution"><strong>Point de vigilance :</strong> {report.analysis.caution}</p></>
          : <p className="muted">{report.recommendations.length ? providerMessages[status] ?? 'Les mesures sont limitées : examinez les pistes ci-dessous avant de conclure sur les usages.' : 'L’IA n’a pas été sollicitée. Les mesures disponibles ne déclenchent aucune piste selon les seuils pilotes ; cela ne constitue pas une validation de tous les usages.'}</p>}
      </div>
      <DaysToReview report={report} />
      {report.recommendations.length > 0 && <ActionList actions={report.recommendations} rooms={report.rooms} ranked expandFirst idPrefix="room" analysis={authored ? report.analysis : null} providerName="Groq" />}
      {otherActions.length > 0 && <details className="report-fold"><summary>Autres pistes OptiSpace · {otherActions.length}</summary>
        <ActionList actions={otherActions} rooms={report.rooms} />
      </details>}
      <p className="room-analysis-limit">À valider par le facility manager. La présence ne mesure pas le nombre de participants ; les durées réservées vides ne prouvent ni un no-show, ni une cause, ni une économie réalisable. Aucune réservation n’est modifiée par cette analyse.</p>
      {authored && <details className="report-fold report-method"><summary>Vérifier la génération</summary>
        <p>Analyse reçue de Groq · {report.summary.model_version} · Consigne {report.summary.prompt_version}. Le serveur contrôle la structure, les références et certaines formulations hors périmètre ; les interprétations restent à relire.</p>
      </details>}
    </>}
  </div>
}

export function RoomAnalysis({ ins, loadError, period, onPeriodChange }) {
  const [schedule, setSchedule] = useState({ start: 9, end: 18, weekdays: true })
  const [snapshot, setSnapshot] = useState(null)
  const [refresh, setRefresh] = useState(0)
  const [busy, setBusy] = useState('facts')
  const [error, setError] = useState(null)
  const request = useRef(null)
  const heading = useRef(null)
  // Polling updates the live indicators separately. Keep this analysis snapshot stable until a
  // deliberate request or a scope change, so a refresh cannot erase an analysis being read.
  const scope = useRef(null)
  const context = `${ins?.key ?? ''}|${schedule.start}|${schedule.end}|${schedule.weekdays}`
  const report = snapshot?.context === context ? snapshot.report : null

  useEffect(() => {
    setSnapshot(null)
    setError(null)
    if (!ins?.analysisPath) return
    const controller = new AbortController()
    request.current = controller
    scope.current = { path: ins.analysisPath, period: ins.period }
    setBusy('facts')
    api.get(pathFor(scope.current, schedule), { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setSnapshot({ context, report: result })
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(null)
    })
    return () => { controller.abort(); request.current?.abort() }
    // `context` identifies the room, period and schedule, rather than each live polling response.
  }, [context, refresh])

  async function generate() {
    if (busy || !report?.totals.observed_min || !report.eligible_actions.length) return
    const controller = new AbortController()
    request.current = controller
    setBusy('analysis')
    setError(null)
    try {
      const result = await api.post(pathFor(scope.current, schedule), undefined, false, { signal: controller.signal, timeoutMs: 60000 })
      if (!controller.signal.aborted) {
        setSnapshot({ context, report: result })
        requestAnimationFrame(() => heading.current?.focus({ preventScroll: true }))
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure)
    } finally {
      if (!controller.signal.aborted) setBusy(null)
    }
  }

  function cancel() { request.current?.abort(); setBusy(null) }
  const canAnalyze = report?.totals.observed_min > 0 && report.eligible_actions.length > 0
  return <section className="card room-summary room-analysis" aria-labelledby="room-analysis-title">
    <div className="room-analysis-heading"><div><p className="report-eyebrow">Aide à la décision · Facility manager</p>
      <h2 id="room-analysis-title">Que faire pour cette salle ?</h2>
      <p>Repérer les écarts, cibler les vérifications et suivre leur effet.</p></div>
      <Button variant="p" busy={busy === 'analysis'} disabled={!!busy || !canAnalyze} onClick={generate}
        aria-describedby={report && !report.totals.observed_min ? 'room-analysis-unavailable' : 'room-analysis-purpose'}>
        {busy === 'analysis' ? 'Analyse en cours…' : report?.summary.provider_status === 'unavailable' ? 'Réessayer l’analyse' : 'Analyser cette salle'}
      </Button>
    </div>
    <p id="room-analysis-purpose" className="room-analysis-purpose">Groq approfondit la première priorité et propose des étapes d’investigation à partir des mesures ci-dessous.</p>
    <div className="room-analysis-filters">
      <label className="field">Période analysée<select className="input" aria-label="Période de l’analyse" value={period} onChange={(event) => onPeriodChange(event.target.value)}>
        {Object.entries(PERIODS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label className="field">De<select className="input" aria-label="Heure de début de l’analyse" value={schedule.start} onChange={(event) => setSchedule({ ...schedule, start: Number(event.target.value) })}>
        {hours.filter((hour) => hour < schedule.end).map((hour) => <option key={hour} value={hour}>{hour} h</option>)}
      </select></label>
      <label className="field">À<select className="input" aria-label="Heure de fin de l’analyse" value={schedule.end} onChange={(event) => setSchedule({ ...schedule, end: Number(event.target.value) })}>
        {hours.filter((hour) => hour > schedule.start).map((hour) => <option key={hour} value={hour}>{hour} h</option>)}
      </select></label>
      <label className="field">Jours analysés<select className="input" value={String(schedule.weekdays)} onChange={(event) => setSchedule({ ...schedule, weekdays: event.target.value === 'true' })}>
        <option value="true">Lundi à vendredi</option><option value="false">Tous les jours</option>
      </select></label>
      <span className="muted">Heure de Paris</span>
      <Button variant="g" disabled={!!busy || !ins} onClick={() => setRefresh((value) => value + 1)}>Actualiser les constats</Button>
    </div>
    {!ins ? <p role="status">{loadError ? errorText(loadError) : 'Calcul des indicateurs en cours.'}</p> : null}
    {busy === 'facts' && ins && <p role="status">Calcul des constats sur ces horaires…</p>}
    {busy === 'analysis' && <RequestWait analysis onCancel={cancel} />}
    {error && <p role="alert">{errorText(error)}</p>}
    {report && <RoomAnalysisContent report={report} period={period} onPeriodChange={onPeriodChange} headingRef={heading} />}
  </section>
}

function pathFor(scope, schedule) {
  const query = new URLSearchParams({ from: scope.period.from, to: scope.period.to,
    start_hour: schedule.start, end_hour: schedule.end, weekdays_only: schedule.weekdays })
  return `${scope.path}?${query}`
}
