import { useEffect, useState } from 'react'
import { api } from '../../api.js'
import { errorText, floorLabel, SPACE_TYPES } from '../../messages.js'
import { Link, useRoute } from '../../router.jsx'
import { fmtAgo, toParis } from '../../time.js'
import { usePolling } from '../../usePolling.js'
import { Button } from '../../ui/Button.jsx'
import { ConfirmDialog } from '../../ui/ConfirmDialog.jsx'
import { EmptyState } from '../../ui/EmptyState.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { PageHeader } from '../../ui/Shell.jsx'
import { toast } from '../../ui/Toast.jsx'
import { ClientsTable, Legend, Panel, status, Tile } from './charts.jsx'
import { colorOf, DEVICE_COLORS, dayDiff, dayOf, eur, eurUnit, hours } from './series.js'
import './staff.css'

const SHORT = new Intl.DateTimeFormat('fr-FR', { month: 'short', timeZone: 'UTC' })
const WEEK = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const DEFAULT_LOCK = '2028-12-31'
const DEFAULT_PRICE_CENTS = 3900
const href = (org) => `/clients?org=${encodeURIComponent(org)}`
const cents = (euros) => Math.round(Number(euros) * 100)

export function Clients() {
  const org = useRoute().query.get('org')
  return org ? <Company key={org} org={org} /> : <List />
}

// Stable identity: usePolling restarts on a new fn.
const loadOverview = () => api.get('/platform/overview')

function List() {
  const { data, error } = usePolling(loadOverview, 30000)
  const header = <PageHeader title="Clients" />
  if (!data) return <>{header}{error ? <EmptyState title="Chargement impossible">{errorText(error)}</EmptyState> : <Loader label="Chargement des clients" />}</>
  const colors = colorOf(data.companies)
  if (!data.companies.length) return <>{header}<EmptyState title="Aucun client">Une entreprise apparaît ici dès qu’un compte y est rattaché.</EmptyState></>
  return <>{header}<ClientsTable companies={data.companies} colorFor={(c) => colors.get(c.organization).color} href={(c) => href(c.organization)} /></>
}

// "dans 40 jours", "aujourd’hui", "échu depuis 3 jours" for a Paris date.
function inDays(iso) {
  const n = dayDiff(toParis(new Date()).date, iso)
  const s = (k) => `${k} jour${k > 1 ? 's' : ''}`
  return n === 0 ? 'aujourd’hui' : n > 0 ? `dans ${s(n)}` : `échu depuis ${s(-n)}`
}

// Twelve Paris months ending now, "2026-01" ... "2026-12".
function lastMonths() {
  const [y, m] = toParis(new Date()).date.split('-').map(Number)
  return Array.from({ length: 12 }, (_, i) => {
    const d = new Date(Date.UTC(y, m - 12 + i, 1))
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`
  })
}

// Single-series line of the 12 monthly values, with a title tooltip on every point.
function MrrLine({ values, months, name }) {
  const top = Math.max(1, ...values)
  const x = (i) => 40 + i * 40
  const y = (v) => 160 - (v / top) * 140
  const label = (ym) => `${SHORT.format(new Date(`${ym}-01T00:00:00Z`))} ${ym.slice(0, 4)}`
  return (
    <svg viewBox="0 0 520 180" className="sc-line-svg" role="img" aria-label={`Revenu mensuel de ${name} : ${values.map((v, i) => `${label(months[i])} ${eur(v)}`).join(', ')}`} style={{ width: '100%', height: 'auto' }}>
      {[[20, top], [90, top / 2]].map(([py, v]) => <g key={py}><line x1="40" y1={py} x2="520" y2={py} stroke="#EEF1F5" /><text x="34" y={py + 4} textAnchor="end" fontSize="11" fill="#5B6676">{eur(v)}</text></g>)}
      <line x1="40" y1="160" x2="520" y2="160" stroke="#C2C9D3" /><text x="34" y="164" textAnchor="end" fontSize="11" fill="#5B6676">0</text>
      <polyline points={values.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke="#257de0" strokeWidth="2" strokeLinejoin="round" />
      {values.map((v, i) => <circle key={months[i]} cx={x(i)} cy={y(v)} r="4" fill="#257de0" stroke="#fff" strokeWidth="2"><title>{`${label(months[i])} : ${eur(v)}`}</title></circle>)}
      <text x="40" y="178" fontSize="11" fill="#5B6676">{label(months[0])}</text>
      <text x="480" y="178" fontSize="11" fill="#5B6676" textAnchor="end">{label(months[11])}</text>
    </svg>
  )
}

const field = (label, props) => <label className="field"><span className="lbl">{label}</span><input className="input" style={{ width: '100%' }} {...props} /></label>

// Fiche form: always sends the four fields, PUT replaces the whole fiche.
function Fiche({ company, onSaved, onCancel }) {
  const [v, setV] = useState({
    name: company.name,
    signed_on: company.signed_on ?? toParis(new Date()).date,
    renewal_on: company.renewal_on ?? '',
    price_locked_until: company.price_locked_until ?? DEFAULT_LOCK,
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const bind = (k) => ({ value: v[k], onChange: (e) => setV({ ...v, [k]: e.target.value }) })
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.put(`/platform/companies/${encodeURIComponent(company.organization)}`, { ...v, renewal_on: v.renewal_on || null }))
      toast('Fiche enregistrée')
    } catch (err) {
      setError(err)
    }
    setBusy(false)
  }
  return (
    <form className="card sc-fiche" onSubmit={save} aria-label="Fiche entreprise">
      {field('Nom', { type: 'text', required: true, maxLength: 100, ...bind('name') })}
      {field('Client depuis', { type: 'date', required: true, ...bind('signed_on') })}
      {field('Renouvellement', { type: 'date', ...bind('renewal_on') })}
      {field('Tarif garanti jusqu’au', { type: 'date', required: true, ...bind('price_locked_until') })}
      <span style={{ display: 'flex', gap: 8 }}>
        {onCancel && <Button onClick={onCancel}>Annuler</Button>}
        <Button variant="p" type="submit" busy={busy}>Enregistrer</Button>
      </span>
      {error && <span className="sc-err" role="alert" style={{ gridColumn: '1 / -1' }}>{errorText(error)}</span>}
    </form>
  )
}

function Parc({ spaces }) {
  const state = (s) => ({
    in_service: ['En service', DEVICE_COLORS.in_service, 'none'],
    offline: [s.last_seen_at ? `Hors ligne, vu ${fmtAgo(s.last_seen_at)}` : 'Hors ligne', DEVICE_COLORS.offline, 'none'],
    sealed: ['Scellé', DEVICE_COLORS.sealed, 'none'],
    no_device: ['Sans boîtier', 'transparent', '1px solid #8A94A3'],
  })[s.state]
  return (
    <section className="card rows" aria-label="Parc">
      <div className="sc-ph" style={{ padding: '16px 18px 10px' }}><h2>Parc</h2><span className="muted">{spaces.length} espace{spaces.length > 1 ? 's' : ''} · noms masqués</span></div>
      {spaces.map((s) => {
        const [text, color, border] = state(s)
        return (
          <div key={s.code} className="hl sc-space" style={{ paddingInline: 18 }}>
            <code>{s.code}</code>
            <span className="muted" style={{ fontSize: 13 }}>{SPACE_TYPES[s.type]} · {floorLabel(s.floor)}</span>
            <span className="sc-dot" style={{ color: s.state === 'in_service' ? undefined : '#5B6676' }}><i style={{ background: color, border }} />{text}</span>
          </div>
        )
      })}
      {!spaces.length && <p className="hl muted" style={{ display: 'block', margin: 0, fontSize: 13 }}>Aucun espace pour le moment.</p>}
    </section>
  )
}

function Periods({ company, onChange }) {
  const subs = [...company.subscriptions].sort((a, b) => (a.starts_on < b.starts_on ? -1 : 1))
  const last = subs.at(-1)
  const [form, setForm] = useState({
    starts_on: toParis(new Date()).date,
    rooms: last?.rooms ?? 1,
    price: (last?.room_price_cents ?? DEFAULT_PRICE_CENTS) / 100,
    one_off: 0,
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [confirming, setConfirming] = useState(false)
  const base = `/platform/companies/${encodeURIComponent(company.organization)}/subscriptions`
  const bind = (k) => ({ value: form[k], onChange: (e) => setForm({ ...form, [k]: e.target.value }) })

  const run = async (call) => {
    setBusy(true)
    setError(null)
    try {
      onChange(await call())
      return true
    } catch (err) {
      setError(err)
      return false
    } finally {
      setBusy(false)
    }
  }
  const add = (e) => {
    e.preventDefault()
    run(() => api.post(base, {
      plan: last?.plan ?? 'Standard', rooms: Number(form.rooms), room_price_cents: cents(form.price), one_off_cents: cents(form.one_off), starts_on: form.starts_on,
    }))
  }
  const remove = async () => {
    await run(() => api.del(`${base}/${last.id}`))
    setConfirming(false)
  }

  return (
    <Panel title="Périodes d’abonnement">
      <div className="stack" style={{ gap: 0 }}>
        <div className="hl sc-period muted" style={{ fontSize: 12, borderTop: 0, paddingTop: 0 }}><span>Période</span><span>Salles</span><span>Prix / salle</span><span>Frais uniques</span><span /></div>
        {subs.map((s) => (
          <div key={s.id} className="hl sc-period num">
            <span>{dayOf(s.starts_on)} → {s.ends_on ? dayOf(s.ends_on) : 'en cours'}</span>
            <span>{s.rooms}</span><span>{eurUnit(s.room_price_cents)}</span><span>{eur(s.one_off_cents)}</span>
            <span style={{ textAlign: 'right' }}>{s === last && <Button variant="g" className="danger" onClick={() => setConfirming(true)}>Supprimer</Button>}</span>
          </div>
        ))}
        {!subs.length && <p className="hl muted" style={{ display: 'block', margin: 0, fontSize: 13 }}>Aucune période pour le moment.</p>}
      </div>
      <form className="sc-form" onSubmit={add}>
        {field('Début', { type: 'date', required: true, ...bind('starts_on') })}
        {field('Salles', { type: 'number', min: 1, step: 1, required: true, ...bind('rooms') })}
        {field('Prix / salle (€)', { type: 'number', min: 0, step: 'any', required: true, ...bind('price') })}
        {field('Frais uniques (€)', { type: 'number', min: 0, step: 'any', required: true, ...bind('one_off') })}
        <Button variant="p" type="submit" busy={busy && !confirming}>Ajouter</Button>
      </form>
      {error && <span className="sc-err" role="alert">{errorText(error)}</span>}
      <span className="muted sc-foot">Ajouter une période clôt la période en cours la veille de son début.</span>
      <ConfirmDialog open={confirming} danger title="Supprimer la dernière période ?" confirmLabel="Supprimer" busy={busy} onConfirm={remove} onCancel={() => setConfirming(false)}>
        {last && <>La période du {dayOf(last.starts_on)} ({last.rooms} salles) sera supprimée et la précédente redeviendra la période en cours.</>}
      </ConfirmDialog>
    </Panel>
  )
}

function Company({ org }) {
  const [c, setC] = useState(null)
  const [error, setError] = useState(null)
  const [editing, setEditing] = useState(false)
  useEffect(() => { api.get(`/platform/companies/${encodeURIComponent(org)}`).then(setC, setError) }, [org])

  const crumb = <><Link to="/clients">Clients</Link> / {c?.name ?? '…'}</>
  if (!c) return <><PageHeader title="Client" crumb={crumb} />{error ? <EmptyState title="Chargement impossible">{errorText(error)}</EmptyState> : <Loader label="Chargement de la fiche" />}</>

  const subs = [...c.subscriptions].sort((a, b) => (a.starts_on < b.starts_on ? -1 : 1))
  const months = lastMonths()
  const weeks = c.bookings_by_week
  const top = Math.max(1, ...weeks.map((w) => w.count))
  const devices = c.devices.in_service + c.devices.offline + c.devices.sealed
  const showFiche = !c.complete || editing
  const contract = [
    ['Client depuis', c.signed_on ? dayOf(c.signed_on) : '—'],
    ['Renouvellement', c.renewal_on ? `${dayOf(c.renewal_on)} · ${inDays(c.renewal_on)}` : '—'],
    ['Tarif garanti jusqu’au', c.price_locked_until ? dayOf(c.price_locked_until) : '—'],
    ['Identifiant', c.organization],
  ]
  const saved = (next) => { setC(next); setEditing(false) }

  return (
    <>
      <PageHeader title={c.name} crumb={crumb}>
        <Link to={`/clients/contact?org=${encodeURIComponent(org)}`} className="btn btn-s">Contact FM</Link>
        {c.complete && !editing && <Button variant="p" onClick={() => setEditing(true)}>Modifier la fiche</Button>}
      </PageHeader>
      <div className="stack" style={{ gap: 6, marginTop: -8 }}>
        <span>{status(c)}</span>
        {c.plan && <span className="muted" style={{ fontSize: 13 }}>Formule {c.plan} · {c.rooms} salles · {eurUnit(c.mrr_cents / c.rooms)} HT par salle et par mois</span>}
        {c.risk.reasons.map((r) => <span key={r} className="muted" style={{ fontSize: 13 }}>{r}</span>)}
      </div>

      {showFiche
        ? <Fiche company={c} onSaved={saved} onCancel={c.complete ? () => setEditing(false) : undefined} />
        : <section className="card sc-contract" aria-label="Contrat">{contract.map(([l, v]) => <div key={l}><span>{l}</span><b style={{ fontWeight: 500 }}>{v}</b></div>)}</section>}

      <section aria-label="Chiffres clés" className="sc-tiles">
        <Tile label="Revenu mensuel" value={eur(c.mrr_cents)} note={`${c.rooms} salles facturées`} />
        <Tile label="CA cumulé" value={eur(c.revenue_cents)} note="Abonnements + boîtiers et pose" />
        <Tile label="Boîtiers en service" value={`${c.devices.in_service} / ${devices}`} note={`${c.devices.occupied_now} espaces occupés maintenant`} />
        <Tile label="Heures libérées (30 j)" value={hours(c.freed_min_30d)} note="Salles rendues aux équipes" />
      </section>

      <div className="sc-grid sc-g2">
        <Panel title="Revenu mensuel récurrent" aside="€ HT, 12 derniers mois"><MrrLine values={c.mrr_by_month} months={months} name={c.name} /></Panel>
        <Panel title="Réservations par semaine" aside="12 dernières semaines">
          <div className="sc-wk" role="img" aria-label={`Réservations par semaine : ${weeks.map((w) => `semaine du ${WEEK.format(new Date(`${w.week_start}T00:00:00Z`))} ${w.count}`).join(', ')}`}>
            {weeks.map((w) => <i key={w.week_start} title={`Semaine du ${dayOf(w.week_start)} : ${w.count} réservations`} style={{ height: `${Math.max(2, (w.count / top) * 100)}%` }} />)}
          </div>
          <div className="sc-wk-x num"><span>{weeks[0] && WEEK.format(new Date(`${weeks[0].week_start}T00:00:00Z`))}</span><span>{weeks.at(-1) && WEEK.format(new Date(`${weeks.at(-1).week_start}T00:00:00Z`))}</span></div>
          <Legend items={[{ label: 'Réservations', color: '#257de0' }]} />
          <span className="muted sc-foot">Moyenne {Math.round(weeks.reduce((n, w) => n + w.count, 0) / Math.max(1, weeks.length))} par semaine.</span>
        </Panel>
      </div>

      <div className="sc-grid sc-g4">
        <Parc spaces={c.spaces} />
        <Periods key={c.subscriptions.length} company={c} onChange={setC} />
      </div>
    </>
  )
}
