import { useRef, useState } from 'react'
import { floorLabel } from '../../messages.js'
import { Link } from '../../router.jsx'
import { fmtDuration } from '../../time.js'
import { Button } from '../../ui/Button.jsx'
import { Icon, ICONS } from '../../ui/Icon.jsx'
import { ReportTrend } from './ReportTrend.jsx'
import { compareRooms, leaders } from './roomComparison.js'

const nf = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })
const pct = (number) => number == null ? 'Non mesuré' : `${nf.format(number)} %`

export function RoomHighlights({ rooms }) {
  const reliableCount = rooms.filter((room) => room.reliable).length
  return <div className="room-highlights" aria-label="Repères sur les salles">
    {[
      ['Plus réservée', 'reserved_initial_min', false],
      ['Plus utilisée', 'occupancy_pct', false],
      ['Moins utilisée', 'occupancy_pct', true],
    ].map(([label, metric, ascending]) => {
      const selected = metric === 'occupancy_pct' && reliableCount < 2 ? [] : leaders(rooms, metric, ascending)
      return <div key={label}>
        <span className="room-highlight-label">{label}</span>
        <strong>{selected.length ? selected[0].name : 'Comparaison indisponible'}</strong>
        <span>{selected.length ? <>{metric === 'occupancy_pct' ? `${pct(selected[0].current[metric])} du temps observé` : `${fmtDuration(selected[0].current[metric])} réservées`}{selected.length > 1 && ` · ${selected.length} salles ex æquo`}</>
          : metric === 'occupancy_pct' ? 'Au moins deux salles avec des mesures fiables sont nécessaires.' : 'Aucune réservation sur la période.'}</span>
      </div>
    })}
  </div>
}

function RoomDetail({ room, report, onClose }) {
  const current = room.current
  const before = room.previous
  const comparable = room.reliable && before.coverage_pct >= report.rules.coverage_pct && before.observed_min >= report.rules.observed_min
  const delta = comparable && current.occupancy_pct != null && before.occupancy_pct != null ? current.occupancy_pct - before.occupancy_pct : null
  return <section className="room-detail" aria-labelledby="room-detail-title">
    <div className="room-detail-header">
      <div><p className="report-eyebrow">Fiche d’usage · {floorLabel(room.floor)}</p><h4 id="room-detail-title" tabIndex={-1}>{room.name}</h4>
        <p>{room.capacity} places · {room.equipment.join(' · ') || 'Aucun équipement déclaré'}</p></div>
      <Button onClick={onClose}>Fermer la fiche</Button>
    </div>
    {room.description && <p className="room-description">{room.description}</p>}
    {!room.reliable && <p className="room-quality-note"><Icon d={ICONS.warn} />Couverture de {pct(current.coverage_pct)} : l’occupation disponible reste partielle. Cette salle est exclue des classements d’usage.</p>}
    <dl className="room-detail-metrics">
      {[
        ['Réservations', current.reservation_count, `${fmtDuration(current.reserved_initial_min)} réservées`],
        ['Présence détectée', fmtDuration(current.occupied_min), `${pct(current.occupancy_pct)} sur ${fmtDuration(current.observed_min)} mesurées`],
        ['Réservé mais vide', fmtDuration(current.reserved_empty_min), `${pct(current.reserved_empty_pct)} du temps réservé observable`],
        ['Temps libéré', fmtDuration(current.released_min), `${fmtDuration(current.reused_released_min)} réutilisées après libération`],
        ['Usage sans réservation', fmtDuration(current.unreserved_min), `${pct(current.unreserved_pct)} du temps occupé`],
        ['Évolution de l’occupation', delta == null ? 'Non comparable' : `${delta > 0 ? '+' : ''}${nf.format(delta)} points`, delta == null ? 'Mesures fiables requises sur les deux périodes' : 'Par rapport à la période précédente de même durée'],
      ].map(([label, number, help]) => <div key={label}><dt>{label}</dt><dd>{number}</dd><dd className="report-help">{help}</dd></div>)}
    </dl>
    <details className="report-fold"><summary>Voir l’évolution quotidienne de cette salle</summary>
      <ReportTrend key={room.id} report={{ ...report, totals: current, trend: room.trend }} />
    </details>
    <details className="report-fold"><summary>Présence, absences et qualité des mesures</summary>
      <dl className="room-detail-facts">
        <div><dt>Couverture</dt><dd>{pct(current.coverage_pct)} · {fmtDuration(current.observed_min)} mesurées sur {fmtDuration(current.period_min)}</dd></div>
        <div><dt>Sans observation</dt><dd>{fmtDuration(current.unknown_min)} · {fmtDuration(current.reserved_unknown_min)} réservées sans mesure</dd></div>
        <div><dt>Première présence</dt><dd>{current.arrival_avg_min == null ? 'Non évaluable' : `${nf.format(current.arrival_avg_min)} min en moyenne`} · {current.arrival_sample_count} réservation(s) évaluables, {current.arrival_unevaluated_count} non évaluables</dd></div>
        <div><dt>Libérations pour absence initiale</dt><dd>{current.no_show_released_count} · {current.release_failed_count} libération(s) échouée(s)</dd></div>
      </dl>
    </details>
    <p className="report-help">La capacité décrit la salle. Le capteur détecte une présence, sans compter les participants. Les équipements ne prouvent pas une préférence des utilisateurs.</p>
    <Link className="btn btn-s" to={`/admin/spaces?id=${encodeURIComponent(room.id)}`}>Ouvrir la salle et son historique <Icon d="M5 12h14M13 6l6 6-6 6" /></Link>
  </section>
}

export function RoomComparison({ report }) {
  const [filters, setFilters] = useState({ search: '', equipment: '', capacity: '', sort: 'reserved_initial_min', ascending: false })
  const [selected, setSelected] = useState(null)
  const detail = useRef(null)
  const lastTrigger = useRef(null)
  const rooms = compareRooms(report.rooms, filters)
  const equipment = [...new Set(report.rooms.flatMap((room) => room.equipment))].sort((a, b) => a.localeCompare(b, 'fr'))
  const current = rooms.find((room) => room.id === selected)
  function update(key, next) { setFilters((previous) => ({ ...previous, [key]: next })) }
  function pick(room, event) {
    lastTrigger.current = event.currentTarget
    setSelected(room.id)
    requestAnimationFrame(() => {
      detail.current?.querySelector('h4')?.focus({ preventScroll: true })
      detail.current?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
    })
  }
  return <>
    <div className="report-panel-heading"><h4>Chaque salle a son usage.</h4><p>Comparez les réservations et la présence réelle, puis ouvrez une fiche pour comprendre les écarts.</p></div>
    <div className="room-comparison-filters">
      <label className="field room-search">Rechercher une salle<input className="input" type="search" placeholder="Nom de la salle" value={filters.search} onChange={(event) => update('search', event.target.value)} /></label>
      <label className="field">Équipement<select className="input" value={filters.equipment} onChange={(event) => update('equipment', event.target.value)}><option value="">Tous les équipements</option>{equipment.map((item) => <option key={item}>{item}</option>)}</select></label>
      <label className="field">Capacité minimum<input className="input" type="number" min="1" step="1" placeholder="Toutes" value={filters.capacity} onChange={(event) => update('capacity', event.target.value)} /></label>
      <label className="field">Trier par<select className="input" value={`${filters.sort}|${filters.ascending}`} onChange={(event) => {
        const [sort, ascending] = event.target.value.split('|'); setFilters((previous) => ({ ...previous, sort, ascending: ascending === 'true' }))
      }}>
        <option value="reserved_initial_min|false">Les plus réservées</option><option value="occupancy_pct|false">Les plus utilisées</option><option value="occupancy_pct|true">Les moins utilisées</option>
        <option value="coverage_pct|true">Mesures à vérifier</option><option value="name|true">Nom de la salle</option>
      </select></label>
    </div>
    <p className="report-help" role="status">{rooms.length} salle{rooms.length > 1 ? 's' : ''} affichée{rooms.length > 1 ? 's' : ''} sur {report.rooms.length} · réservations classées par durée · occupation classée uniquement si les mesures sont fiables.</p>
    <div className="report-table-scroll" role="region" aria-label="Comparaison des salles" tabIndex={0}>
      <table className="report-room-table room-comparison-table">
        <thead><tr>{['Salle et équipements', 'Réservations', 'Occupation mesurée', 'Réservé mais vide', 'Mesures', ''].map((label, index) => <th scope="col" key={index}>{label || <span className="sr-only">Détail</span>}</th>)}</tr></thead>
        <tbody>{rooms.map((room) => <tr key={room.id} aria-selected={selected === room.id}>
          <th scope="row"><button type="button" className="room-name" onClick={(event) => pick(room, event)} aria-expanded={selected === room.id} aria-controls="room-detail-region">{room.name}</button>
            <small>{room.capacity} places · {floorLabel(room.floor)}</small><small>{room.equipment.join(' · ') || 'Aucun équipement déclaré'}</small></th>
          <td data-label="Réservations"><strong className="num">{fmtDuration(room.current.reserved_initial_min)}</strong><small>{room.current.reservation_count} réservation(s)</small></td>
          <td data-label="Occupation"><strong className="num">{room.reliable ? pct(room.current.occupancy_pct) : 'À confirmer'}</strong>
            {room.reliable && <span className="room-usage-bar" aria-hidden="true"><i style={{ width: `${Math.min(100, room.current.occupancy_pct ?? 0)}%` }} /></span>}
            <small>{fmtDuration(room.current.occupied_min)} détectées{!room.reliable && ' · mesures partielles'}</small></td>
          <td data-label="Réservé mais vide"><strong className="num">{fmtDuration(room.current.reserved_empty_min)}</strong><small>{pct(room.current.reserved_empty_pct)} du réservé observable</small></td>
          <td data-label="Couverture"><span className={`room-reliability${room.reliable ? ' is-reliable' : ''}`}><Icon d={room.reliable ? 'M5 12l4 4L19 6' : ICONS.warn} size={14} />{pct(room.current.coverage_pct)}</span><small>{room.reliable ? 'Exploitables' : 'À vérifier'}</small></td>
          <td><Button aria-label={`Voir le détail de ${room.name}`} aria-expanded={selected === room.id} aria-controls="room-detail-region" onClick={(event) => pick(room, event)}>Explorer <Icon d="M5 12h14M13 6l6 6-6 6" size={14} /></Button></td>
        </tr>)}</tbody>
      </table>
      {!rooms.length && <div className="room-empty"><p>Aucune salle ne correspond à ces filtres.</p><Button onClick={() => setFilters({ search: '', equipment: '', capacity: '', sort: 'reserved_initial_min', ascending: false })}>Réinitialiser les filtres</Button></div>}
    </div>
    <div id="room-detail-region" ref={detail}>{current && <RoomDetail room={current} report={report} onClose={() => { setSelected(null); lastTrigger.current?.focus() }} />}</div>
  </>
}
