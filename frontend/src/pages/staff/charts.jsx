import { Link } from '../../router.jsx'
import { Icon, ICONS } from '../../ui/Icon.jsx'
import { dayOf, eur, fr1, niceTop } from './series.js'

// Flex-div charts, no library. Every mark carries a title tooltip; colours come from series.js.
export const Legend = ({ items }) => (
  <span className="sc-legend">{items.map((i) => <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>)}</span>
)

// One column per label, series stacked bottom-up; series = [{key, label, color, values}].
export function StackedColumns({ labels, series, format }) {
  const totals = labels.map((_, i) => series.reduce((n, s) => n + s.values[i], 0))
  const top = Math.max(1, ...totals)
  return (
    <div className="sc-cols">
      <div className="sc-y num" aria-hidden="true"><span>{format(top)}</span><span>{format(top / 2)}</span><span>0</span></div>
      <div className="sc-plot" role="img" aria-label={`Total par mois : ${labels.map((l, i) => `${l} ${format(totals[i])}`).join(', ')}`}>
        {labels.map((l, i) => (
          <div key={l} className="sc-col" style={{ height: `${(totals[i] / top) * 100}%` }}
            title={`${l} : ${format(totals[i])}${series.filter((s) => s.values[i]).map((s) => `, ${s.label} ${format(s.values[i])}`).join('')}`}>
            {series.filter((s) => s.values[i]).map((s) => <i key={s.key} style={{ flex: s.values[i], background: s.color }} />)}
          </div>
        ))}
      </div>
      <div className="sc-x num" aria-hidden="true">{labels.map((l) => <span key={l}>{l}</span>)}</div>
    </div>
  )
}

// One horizontal bar per item, scaled to the largest; href makes the row a link.
export function HBars({ items, format }) {
  const top = Math.max(1, ...items.map((i) => i.value))
  return (
    <div className="stack" style={{ gap: 12 }}>
      {items.map((i) => {
        const body = (
          <>
            <span className="sc-line"><span>{i.label}</span><b className="num">{format(i.value)}</b></span>
            <span className="sc-track"><i title={`${i.label} : ${format(i.value)}`} style={{ width: `${(i.value / top) * 100}%`, background: i.color }} /></span>
          </>
        )
        return i.href ? <Link key={i.key} to={i.href} className="sc-hbar">{body}</Link> : <div key={i.key} className="sc-hbar">{body}</div>
      })}
    </div>
  )
}

// One vertical bar per item with its value above and its label below.
export function Columns({ items, format }) {
  const top = Math.max(1, ...items.map((i) => i.value))
  return (
    <div className="sc-vcols" style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}>
      {items.map((i) => (
        <div key={i.key} className="sc-vcol">
          <b className="num">{format(i.value)}</b>
          <i title={`${i.label} : ${format(i.value)}`} style={{ height: `${Math.max(2, (i.value / top) * 130)}px`, background: i.color }} />
          <span>{i.label}</span>
        </div>
      ))}
    </div>
  )
}

// Weekly counts: 3 ticks, gridlines, dashed average, max value above its bar, tooltip on hover/focus (CSS); bars are buttons so a tap focuses them on iOS.
export function WeekBars({ weeks, label, summary }) {
  const counts = weeks.map((w) => w.count)
  const max = Math.max(0, ...counts)
  const top = niceTop(max)
  const avg = counts.reduce((n, c) => n + c, 0) / Math.max(1, counts.length)
  const tip = (w) => `Semaine du ${label(w.week_start)} : ${w.count} réservation${w.count === 1 ? '' : 's'}`
  const peak = counts.indexOf(max)
  return (
    <div className="sc-wk">
      <div className="sc-y num" aria-hidden="true"><span>{top}</span><span>{top / 2}</span><span>0</span></div>
      <div className="sc-wk-plot" role="group" aria-label={summary}>
        <i className="g" style={{ bottom: '50%' }} /><i className="g" style={{ bottom: '100%' }} />
        {weeks.map((w, k) => (
          <button key={w.week_start} type="button" className="sc-wk-b" data-tip={tip(w)} aria-label={tip(w)} onKeyDown={(e) => e.key === "Escape" && e.currentTarget.blur()}>
            <i className={w.count ? '' : 'zero'} style={w.count ? { height: `max(2px, ${(w.count / top) * 100}%)` } : undefined}>
              {k === peak && max > 0 && <b className="num">{max}</b>}
            </i>
          </button>
        ))}
        {/* Label on the side away from the highest bar so it never covers that bar's value. */}
        <p className={`sc-wk-avg ${peak < weeks.length / 2 ? 'r' : ''}`} style={{ bottom: `${(avg / top) * 100}%` }}><span className="num">moyenne {fr1(avg)}</span></p>
      </div>
    </div>
  )
}

// Segments share the width of `total`; the unfilled rest stays empty.
export function StackedBar({ segments, total }) {
  return (
    <span className="sc-sbar">
      {segments.filter((s) => s.value > 0).map((s) => <i key={s.label} title={s.label} style={{ width: `${(s.value / Math.max(1, total)) * 100}%`, background: s.color }} />)}
    </span>
  )
}

// rows from series.timeline(); todayIndex is today's position (0..1) on the axis.
// Solid bar since -> today, dashed today -> renewal, diamond at renewal, red tick at the end of the price lock.
export function Timeline({ rows, todayIndex, from, to, fmt }) {
  const pc = (v) => `${v * 100}%`
  return (
    <div className="sc-tl">
      <div className="sc-tl-ax num" aria-hidden="true"><span /><span><span>{fmt(from)}</span><span>aujourd’hui</span><span>{fmt(to)}</span></span></div>
      {rows.map((r) => (
        <div key={r.key} className="sc-tl-row">
          <span>{r.label}</span>
          <div className="sc-tl-track">
            <i className="today" style={{ left: pc(todayIndex) }} />
            <i className="since" title={`${r.label} : client depuis le ${fmt(r.since)}`} style={{ left: pc(r.start), width: pc(Math.max(0.005, todayIndex - r.start)), background: r.color }} />
            {r.renewal != null && r.renewal > todayIndex && <i className="rest" style={{ left: pc(todayIndex), width: pc(r.renewal - todayIndex), borderColor: r.color }} />}
            {r.renewal != null && <i className="renew" title={`Renouvellement le ${fmt(r.renewalOn)}`} style={{ left: pc(r.renewal) }} />}
            {r.lock != null && <i className="lock" title={`Fin du tarif garanti le ${fmt(r.lockOn)}`} style={{ left: pc(r.lock) }} />}
          </div>
        </div>
      ))}
    </div>
  )
}

const CHECK = 'M5 12.5l4.5 4.5L19 7.5'
// level -> [label, .tag tone, icon]
export const RISK = { ok: ['OK', 'good', CHECK], watch: ['À surveiller', 'warn', ICONS.warn], risk: ['À risque', 'bad', ICONS.warn] }

// Icon + label, never colour alone.
export const Badge = ({ label, tone, d }) => <span className={`tag sc-badge ${tone}`}><Icon d={d} size={12} strokeWidth={2.2} />{label}</span>

export function RiskBadge({ level }) {
  const [label, tone, d] = RISK[level]
  return <Badge label={label} tone={tone} d={d} />
}

// Company row -> badge: fiche missing, installation under way, else the risk level.
export function status(c) {
  if (!c.complete) return <Badge label="À compléter" tone="" d={ICONS.settings} />
  if (c.devices.in_service === 0 && c.devices.sealed > 0) return <Badge label="Installation en cours" tone="" d={ICONS.clock} />
  return <RiskBadge level={c.risk.level} />
}

export const Tile = ({ label, value, note, tone }) => (
  <div className="card sc-tile"><span className="muted">{label}</span><b className="num">{value}</b><span className={`sc-note ${tone ?? 'muted'}`}>{note}</span></div>
)

export const Panel = ({ title, aside, children }) => (
  <section className="card sc-panel">
    <div className="sc-ph"><h2>{title}</h2>{aside && <span className="muted">{aside}</span>}</div>
    {children}
  </section>
)

// One .hl row per company, each linking to href(company).
export const ClientsTable = ({ companies, colorFor, href }) => (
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
)
