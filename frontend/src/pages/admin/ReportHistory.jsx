import { useEffect, useState } from 'react'
import { api } from '../../api.js'
import { errorText } from '../../messages.js'
import { Button } from '../../ui/Button.jsx'

const date = (value) => new Date(value).toLocaleString('fr-FR', { timeZone: 'Europe/Paris' })
const STATUS = { retained: 'Retenue', dismissed: 'Écartée', pending: 'À examiner' }

export function ReportHistory({ revision, onOpen, disabled }) {
  const [page, setPage] = useState(0)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [opening, setOpening] = useState(null)
  const [refresh, setRefresh] = useState(0)
  useEffect(() => { setPage(0) }, [revision])
  useEffect(() => {
    let cancelled = false
    setError(null)
    setData(null)
    api.get(`/reports/history?limit=10&offset=${page * 10}`).then((result) => {
      if (!cancelled) setData(result)
    }).catch((failure) => { if (!cancelled) setError(failure) })
    return () => { cancelled = true }
  }, [page, revision, refresh])
  async function open(id) {
    setOpening(id)
    setError(null)
    try { onOpen(await api.get(`/reports/history/${id}`)) }
    catch (failure) { setError(failure) }
    finally { setOpening(null) }
  }
  return <section className="card rows report-history" aria-labelledby="report-history-heading">
    <header><h3 id="report-history-heading">Rapports conservés</h3><p>Retrouvez les instantanés de votre entreprise et leurs décisions, sans nouvelle génération IA.</p>
      <Button disabled={Boolean(opening)} onClick={() => setRefresh((value) => value + 1)}>Actualiser l’historique</Button></header>
    {error && <p role="alert">{errorText(error)}</p>}
    {!data && !error && <p role="status">Chargement de l’historique…</p>}
    {data?.items.map((item) => <div className="hl report-history-row" key={item.id}>
      <div><strong>{date(item.created_at)}</strong><p>{item.room_count} salle(s) · {new Date(item.period.from).toLocaleDateString('fr-FR', { timeZone: 'Europe/Paris' })} au {new Date(Date.parse(item.period.to) - 1).toLocaleDateString('fr-FR', { timeZone: 'Europe/Paris' })}</p></div>
      <Button busy={opening === item.id} disabled={disabled || Boolean(opening)} onClick={() => open(item.id)}>Ouvrir le rapport</Button>
    </div>)}
    {data && !data.items.length && <p>Aucun rapport conservé. Une génération manuelle enregistre son instantané et son PDF.</p>}
    {(page > 0 || data?.has_more) && <div className="report-history-pagination">
      <Button disabled={page === 0 || !data || Boolean(opening)} onClick={() => setPage(page - 1)}>Précédents</Button>
      <span>Page {page + 1}</span><Button disabled={!data?.has_more || Boolean(opening)} onClick={() => setPage(page + 1)}>Suivants</Button>
    </div>}
  </section>
}

export function ReportDecisions({ report }) {
  const [history, setHistory] = useState(report.decision_history ?? [])
  const [action, setAction] = useState(report.recommendations[0]?.id ?? '')
  const [status, setStatus] = useState('pending')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  async function record(event) {
    event.preventDefault()
    if (busy || !action || note.trim().length < 3) return
    setBusy(true)
    setError(null)
    try {
      setHistory(await api.post(`/reports/history/${report.report_id}/decisions`, { action_id: action, status, note: note.trim() }))
      setNote('')
    } catch (failure) { setError(failure) }
    finally { setBusy(false) }
  }
  return <section className="report-decisions" aria-labelledby="report-decisions-heading">
    <h4 id="report-decisions-heading">Décisions de l’équipe</h4>
    <p>Conservez votre avis et son motif. Cette revue ne déclenche aucune action et ne modifie pas le PDF d’origine.</p>
    {report.eligible_actions.length > 0 && <form onSubmit={record}>
      <fieldset disabled={busy} className="report-decision-fields"><legend className="sr-only">Nouvelle décision</legend>
        <label className="field">Proposition<select className="input" value={action} onChange={(event) => setAction(event.target.value)}>
          <option value="" disabled>Choisir une proposition</option>
          {report.eligible_actions.map((item) => <option key={item.id} value={item.id}>{item.room_name} · {item.title}</option>)}
        </select></label>
        <label className="field">Avis<select aria-label="Avis" className="input" value={status} onChange={(event) => setStatus(event.target.value)}>
          {Object.entries(STATUS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <label className="field report-decision-note">Motif<textarea className="input" required minLength={3} maxLength={1000} value={note} onChange={(event) => setNote(event.target.value)} /></label>
        <Button type="submit" busy={busy} disabled={!action || note.trim().length < 3}>Enregistrer la décision</Button>
      </fieldset>
    </form>}
    {error && <p role="alert">{errorText(error)}</p>}
    <div aria-live="polite">
      {history.length ? <ol className="report-decision-log">{history.map((item) => <li className="hl" key={item.id}>
        <strong>{STATUS[item.status]} · {report.eligible_actions.find((candidate) => candidate.id === item.action_id)?.title ?? 'Proposition'}</strong>
        <p>{item.note}</p><small>{item.author} · {date(item.created_at)}</small>
      </li>)}</ol> : <p>Aucune décision enregistrée.</p>}
      {history.length >= 200 && <p>Les deux cents décisions les plus récentes sont affichées. Le journal complet reste conservé.</p>}
    </div>
  </section>
}
