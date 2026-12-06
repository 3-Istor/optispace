import { api } from '../../api.js'
import { errorText } from '../../messages.js'
import { Link } from '../../router.jsx'
import { toParis } from '../../time.js'
import { usePolling } from '../../usePolling.js'
import { EmptyState } from '../../ui/EmptyState.jsx'
import { Icon, ICONS } from '../../ui/Icon.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { PageHeader } from '../../ui/Shell.jsx'
import { Columns, HBars, Legend, StackedBar, StackedColumns, Timeline } from './charts.jsx'
import { colorOf, eur, foldMonthly, hours, timeline } from './series.js'
import './staff.css'

const load = () => api.get('/platform/overview')

const LONG = new Intl.DateTimeFormat('fr-FR', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const SHORT = new Intl.DateTimeFormat('fr-FR', { month: 'short', year: '2-digit', timeZone: 'UTC' })
const DAY = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const month = (fmt, ym) => fmt.format(new Date(`${ym}-01T00:00:00Z`))
const dayOf = (iso) => DAY.format(new Date(`${iso}T00:00:00Z`))
const pct = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1, signDisplay: 'exceptZero' })

const DEVICE_COLORS = { in_service: '#1E56D6', offline: '#8A94A3', sealed: '#D5DCE6' }
const DEVICE_LEGEND = [{ label: 'En service', color: DEVICE_COLORS.in_service }, { label: 'Hors ligne', color: DEVICE_COLORS.offline }, { label: 'Scellés', color: DEVICE_COLORS.sealed }]
const CHECK = 'M5 12.5l4.5 4.5L19 7.5'
// level -> [label, .tag tone, icon]
const RISK = { ok: ['OK', 'good', CHECK], watch: ['À surveiller', 'warn', ICONS.warn], risk: ['À risque', 'bad', ICONS.warn] }

// Icon + label, never colour alone.
const Badge = ({ label, tone, d }) => <span className={`tag sc-badge ${tone}`}><Icon d={d} size={12} strokeWidth={2.2} />{label}</span>

function status(c) {
  if (!c.complete) return <Badge label="À compléter" tone="" d={ICONS.settings} />
  if (c.devices.in_service === 0 && c.devices.sealed > 0) return <Badge label="Installation en cours" tone="" d={ICONS.clock} />
  const [label, tone, d] = RISK[c.risk.level]
  return <Badge label={label} tone={tone} d={d} />
}

const Tile = ({ label, value, note, tone }) => (
  <div className="card sc-tile"><span className="muted">{label}</span><b className="num">{value}</b><span className={`sc-note ${tone ?? 'muted'}`}>{note}</span></div>
)

const Panel = ({ title, aside, children }) => (
  <section className="card sc-panel">
    <div className="sc-ph"><h2>{title}</h2>{aside && <span className="muted">{aside}</span>}</div>
    {children}
  </section>
)

export function Overview() {
  const { data, error } = usePolling(load, 30000)
  const header = <PageHeader title="Vue d’ensemble">{data && <span className="muted" style={{ fontSize: 13 }}>{month(LONG, data.months.at(-1))}</span>}</PageHeader>
  if (!data) return <>{header}{error ? <EmptyState title="Chargement impossible">{errorText(error)}</EmptyState> : <Loader label="Chargement de la vue d’ensemble" />}</>

  const { months, totals, companies, deadlines } = data
  const colors = colorOf(companies)
  const series = foldMonthly(companies, colors)
  const sum = (i) => companies.reduce((n, c) => n + c.mrr_by_month[i], 0)
  const [prev, last] = [sum(10), sum(11)]
  const change = prev ? `${pct.format(((last - prev) / prev) * 100)} % vs ${month(new Intl.DateTimeFormat('fr-FR', { month: 'long', timeZone: 'UTC' }), months[10])}` : '—'
  const risky = companies.filter((c) => c.risk.level === 'risk').length
  const watch = companies.filter((c) => c.risk.level === 'watch')
  const flagged = companies.filter((c) => c.risk.level !== 'ok').sort((a, b) => (a.risk.level === 'risk' ? 0 : 1) - (b.risk.level === 'risk' ? 0 : 1))
  const fleetMax = Math.max(1, ...companies.map((c) => c.devices.in_service + c.devices.offline + c.devices.sealed))
  const colorFor = (c) => colors.get(c.organization).color
  const today = toParis(new Date()).date
  const tl = timeline(companies, colors, today)
  const next = deadlines[0]
  const href = (c) => `/clients?org=${encodeURIComponent(c.organization)}`

  return (
    <>
      {header}
      <section aria-label="Chiffres clés" className="sc-tiles">
        <Tile label="Revenu mensuel récurrent" value={eur(totals.mrr_cents)} note={change} tone={prev && last >= prev ? 'good' : 'muted'} />
        <Tile label="Clients" value={totals.clients} note={risky + watch.length ? `${risky} à risque, ${watch.length} à surveiller` : 'Aucun signal'} tone={risky ? 'bad' : 'muted'} />
        <Tile label="Boîtiers en service" value={`${totals.devices_in_service} / ${totals.devices_total}`} note={`${totals.occupied_now} espaces occupés maintenant`} />
        <Tile label="Heures libérées (30 j)" value={hours(totals.freed_min_30d)} note="Salles rendues aux équipes" />
      </section>

      <div className="sc-grid sc-g1">
        <Panel title="Revenu mensuel récurrent par client" aside="€ HT, 12 derniers mois">
          <Legend items={series.map((s) => ({ label: s.label, color: s.color }))} />
          <StackedColumns labels={months.map((m) => month(SHORT, m))} series={series} format={eur} />
        </Panel>
        <Panel title="Qui nous rapporte le plus" aside="CA cumulé, € HT">
          <HBars format={eur} items={companies.map((c) => ({ key: c.organization, label: c.name, value: c.revenue_cents, color: colorFor(c), href: href(c) }))} />
          <span className="muted sc-foot">Abonnements + boîtiers et pose facturés.</span>
        </Panel>
      </div>

      <div className="sc-grid sc-g2">
        <Panel title="Boîtiers par client" aside={<Legend items={DEVICE_LEGEND} />}>
          {companies.map((c) => {
            const d = c.devices
            return (
              <div key={c.organization} className="sc-fleet">
                <span className="sc-line"><span>{c.name}</span><span className="muted">{d.in_service} en service · {d.occupied_now} occupés maintenant</span></span>
                <StackedBar total={fleetMax} segments={[
                  { value: d.in_service, color: DEVICE_COLORS.in_service, label: `${c.name} : ${d.in_service} en service` },
                  { value: d.offline, color: DEVICE_COLORS.offline, label: `${c.name} : ${d.offline} hors ligne` },
                  { value: d.sealed, color: DEVICE_COLORS.sealed, label: `${c.name} : ${d.sealed} scellés` },
                ]} />
              </div>
            )
          })}
        </Panel>
        <Panel title="Valeur prouvée : heures libérées" aside="30 derniers jours">
          <Columns format={hours} items={companies.map((c) => ({ key: c.organization, label: c.name, value: c.freed_min_30d, color: colorFor(c) }))} />
          <span className="muted sc-foot">Réservations libérées après une absence détectée : l’argument du renouvellement.</span>
        </Panel>
      </div>

      <div className="sc-grid sc-g3">
        <section className="card rows" aria-labelledby="watch-h">
          <h2 id="watch-h" className="sc-ph" style={{ padding: '16px 18px 10px' }}>Clients à surveiller</h2>
          {flagged.map((c) => (
            <Link key={c.organization} to={href(c)} className="hl hl-2">
              <span className="stack" style={{ gap: 4 }}>
                <b>{c.name}</b>
                {c.risk.reasons.map((r) => <span key={r} className="muted" style={{ fontSize: 13 }}>{r}</span>)}
              </span>
              <Badge label={RISK[c.risk.level][0]} tone={RISK[c.risk.level][1]} d={RISK[c.risk.level][2]} />
            </Link>
          ))}
          <p className="hl muted" style={{ display: 'block', fontSize: 13, margin: 0 }}>
            {flagged.length ? `${companies.length - flagged.length} autres clients : aucun signal.` : 'Aucun client à surveiller.'}
          </p>
        </section>

        <Panel title="Clients depuis et échéances" aside={<Legend items={[{ label: 'Renouvellement ◆', color: '#0E1726' }, { label: 'Fin du tarif garanti', color: '#B4232A' }]} />}>
          {tl.rows.length ? <Timeline {...tl} fmt={dayOf} /> : <span className="muted">Aucune fiche client pour le moment.</span>}
          {next && <span className="muted sc-foot">Prochaine échéance : {next.name}, {{ renewal: 'renouvellement', price_lock: 'fin du tarif garanti', subscription_end: 'fin d’abonnement' }[next.kind]} le {dayOf(next.on)}.</span>}
        </Panel>
      </div>

      <section className="card rows sc-scroll" aria-label="Tous les clients">
        <div className="hl sc-t head"><span>Client</span><span>Abonnement</span><span>Salles</span><span>MRR</span><span>Client depuis</span><span>Statut</span></div>
        {companies.map((c) => (
          <Link key={c.organization} to={href(c)} className="hl sc-t num">
            <span className="sc-name"><i style={{ background: colorFor(c) }} />{c.name}</span>
            <span>{c.plan ?? '—'}</span><span>{c.rooms}</span><span>{eur(c.mrr_cents)}</span>
            <span>{c.signed_on ? dayOf(c.signed_on) : '—'}</span>{status(c)}
          </Link>
        ))}
      </section>
    </>
  )
}
