import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { DEVICE_STATES, deviceState, errorText, floorLabel, SPACE_TYPES } from '../../messages.js'
import { fmtDuration, fmtTime, fromParis, presenceSpans, toParis } from '../../time.js'
import { Link, useRoute } from '../../router.jsx'
import { usePolling } from '../../usePolling.js'
import { Button } from '../../ui/Button.jsx'
import { ConfirmDialog } from '../../ui/ConfirmDialog.jsx'
import { EmptyState } from '../../ui/EmptyState.jsx'
import { Icon, ICONS } from '../../ui/Icon.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { EXIT_MS, Seg } from '../../ui/motion.jsx'
import { PageHeader } from '../../ui/Shell.jsx'
import { StatusBadge } from '../../ui/StatusBadge.jsx'
import { Stepper } from '../../ui/Stepper.jsx'
import { toast } from '../../ui/Toast.jsx'
import { BoxControls, BoxPanel, BoxState } from './Installation.jsx'

const load = async () => {
  const [spaces, devices, settings, installations] = await Promise.all([api.get('/spaces'), api.get('/devices'), api.get('/settings'), api.get('/installations')])
  return { spaces, devices, settings, installations }
}

export const EQUIPMENT = ['Écran', 'Visioconférence', 'Tableau blanc', 'Accessible PMR', 'Paperboard', 'Vidéoprojecteur']
const FLOORS = Array.from({ length: 13 }, (_, i) => i - 2)
const TYPE_KEYS = { meeting_room: ['meeting_min_min', 'meeting_max_min'], individual_booth: ['booth_min_min', 'booth_max_min'] }
const byName = (a, b) => a.name.localeCompare(b.name, 'fr')
const H = 36e5

// Accent- and case-insensitive key: "ecran" finds "Écran".
const fold = (s) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

// JPEG of at most 1280 px on the long side, base64 without the data: prefix.
async function photoBase64(file) {
  const bmp = await createImageBitmap(file)
  const k = Math.min(1, 1280 / Math.max(bmp.width, bmp.height))
  const c = document.createElement('canvas')
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k)
  c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height)
  bmp.close()
  return c.toDataURL('image/jpeg', 0.85).split(',')[1]
}

// min/max_duration_min are effective; the *_override fields are null when the type's default applies.
const durations = (s) => `${fmtDuration(s.min_duration_min)} à ${fmtDuration(s.max_duration_min)}`
  + (s.min_duration_override == null && s.max_duration_override == null ? ' (par défaut)' : '')

// A space with no device has no measured state: grey "Sans boîtier" instead of "Hors ligne".
// A box that does not measure (offline, sealed) shows its own state, rendered as in BoxPanel.
const status = (s, device) => (s.is_active === false
  ? <StatusBadge state="sealed">Hors service</StatusBadge>
  : !device ? <StatusBadge state="sealed">Sans boîtier</StatusBadge>
    : deviceState(device) !== 'active' ? <BoxState state={deviceState(device)} />
      : <StatusBadge state={s.space_state} releaseAt={s.current_reservation?.release_at} />)

// "Camille Martin · 14:00 à 15:00" for the current reservation (booker_name is sent to Facility managers only).
function booking(r) {
  if (!r) return null
  return [r.booker_name, r.start_at && `${fmtTime(r.start_at)} à ${fmtTime(r.end_at)}`].filter(Boolean).join(' · ') || null
}

const tabStyle = (on) => ({
  height: 38, padding: 0, border: 0, background: 'transparent', font: 'inherit', fontSize: 13, fontWeight: 500, cursor: 'pointer',
  borderBottom: `2px solid ${on ? '#1E56D6' : 'transparent'}`, color: on ? '#0E1726' : '#5B6676', marginBottom: -1,
})
const tabBar = (gap, pad = 0) => ({ display: 'flex', gap, padding: `0 ${pad}px`, borderBottom: '1px solid #E4E8EE' })
const attachBox = (device, spaceId) => api.post(`/installations/${encodeURIComponent(device)}/attach`, { space_id: spaceId })

// Tab, selection and sub-tab live in state, seeded from ?tab=, ?id= and ?device= when the data first arrives:
// navigate() would remount the page (App keys it by URL) and reload it.
export function Spaces() {
  const { data, error, refresh } = usePolling(load, 5000)
  const { query } = useRoute()
  const device = query.get('device')
  const [pageTab, setPageTab] = useState(null) // 'add' | 'edit', null until the data says which
  const [picked, setType] = useState(null)
  const [q, setQ] = useState('')
  const [selId, setSelId] = useState(query.get('id')) // ?id= opens that space, as the dashboard tiles do
  const [landing, setLanding] = useState(null) // {id, box} just saved or attached, until the refresh shows it
  const aside = useRef(null)
  const type = picked ?? data?.spaces.find((s) => s.id === selId)?.type ?? 'meeting_room'
  const [tab, setTab] = useState('details')
  const [pick, setPick] = useState('') // free box chosen in the Boîtier sub-tab of a space with none
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState(null) // the space being edited
  const warned = useRef(false)

  const inst = device ? data?.installations.find((i) => i.device_id === device) : undefined
  // A box placed before NFC installation has no installation row, only a device.
  const placedIn = inst?.space_id ?? (device && data?.devices.find((d) => d.id === device)?.space?.id)
  if (data && !pageTab) {
    const asked = query.get('tab')
    setPageTab(['add', 'edit'].includes(asked) ? asked : (inst && !inst.space_id) || !data.spaces.length ? 'add' : 'edit')
    if (placedIn) { setSelId(placedIn); setTab('box') }
  }
  const unknown = !!(device && data && !inst && !placedIn)
  useEffect(() => {
    if (unknown && !warned.current) { warned.current = true; toast(errorText({ code: 'DEVICE_NOT_FOUND' }), 'err') }
  }, [unknown])

  const header = (
    <PageHeader title="Salles et bulles">
      {pageTab !== 'add' && <Button variant="p" disabled={!data} onClick={() => setPageTab('add')}><Icon d="M12 5v14M5 12h14" />Ajouter un espace</Button>}
    </PageHeader>
  )
  if (!data) return <>{header}{error ? <EmptyState title="Chargement impossible">{errorText(error)}</EmptyState> : <Loader label="Chargement des espaces" />}</>

  const { spaces, devices, installations } = data
  const free = installations.filter((i) => !i.space_id && i.control_ready)
  const known = [...new Set([...EQUIPMENT, ...spaces.flatMap((s) => s.equipment ?? [])])]
  const deviceOf = Object.fromEntries(devices.filter((d) => d.space).map((d) => [d.space.id, d]))
  const ofType = spaces.filter((s) => s.type === type).sort(byName)
  const needle = q.trim().toLowerCase()
  const rows = ofType.filter((s) => s.name.toLowerCase().includes(needle))
  const cur = ofType.find((s) => s.id === selId) ?? rows[0] ?? ofType[0]
  const landed = landing && spaces.some((s) => s.id === landing.id) && (!landing.box || deviceOf[landing.id])
  if (landed) setLanding(null)
  const waiting = landing && !landed && landing.id === selId
  const chosen = free.some((i) => i.device_id === pick) ? pick : free[0]?.device_id
  // On a phone the sheet sits under the list: bring it into view.
  const select = (id) => { setSelId(id); setTimeout(() => aside.current?.scrollIntoView({ block: 'nearest' })) }
  const pairButton = (s) => (
    <Button onClick={(e) => { e.stopPropagation(); select(s.id); setTab('box') }}>Associer un boîtier</Button>
  )
  // After a save or an attach: that space, sub-tab Boîtier. box: wait until /devices lists the box too.
  const land = (saved, box) => {
    setPageTab('edit'); setType(saved.type); setSelId(saved.id); setTab('box'); setQ(''); setLanding({ id: saved.id, box }); refresh()
  }
  async function attach(box, spaceId) {
    setBusy(true)
    try { land(await attachBox(box, spaceId), true); toast('Boîtier associé.') } catch (e) { toast(errorText(e), 'err') } finally { setBusy(false) }
  }

  const drawer = form && (
    <SpaceForm space={form} settings={data.settings} known={known} boxId={form.id && deviceOf[form.id]?.id} onClose={() => setTimeout(() => setForm(null), EXIT_MS)}
      onSaved={(s) => { setForm(null); setType(s.type); setSelId(s.id); refresh() }}
      onDeleted={() => { setForm(null); setSelId(null); refresh() }} />
  )

  const edit = !ofType.length ? (
    <EmptyState title="Aucun espace de ce type" actions={<Button variant="p" onClick={() => setPageTab('add')}>Ajouter un espace</Button>}>
      Les espaces créés ici apparaissent dans la recherche des employés.
    </EmptyState>
  ) : (
    <div className="cols" style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 360px)', gap: 16, alignItems: 'start' }}>
      <section className="card sp-list" aria-label="Espaces" style={{ overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          <table className="tbl tbl-stack">
            <thead><tr><th style={{ paddingLeft: 20 }}>Espace</th><th>Capacité</th><th className="c-dur">Durées</th><th>Boîtier</th><th>Statut</th></tr></thead>
            <tbody>
              {rows.map((s) => {
                const device = deviceOf[s.id]
                return (
                  <tr key={s.id} className="row" aria-selected={s.id === cur.id} onClick={() => select(s.id)}>
                    <td style={{ paddingLeft: 20 }}>
                      <span style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', lineHeight: 1.35 }}>
                        <button type="button" className="link" style={{ fontSize: 14, fontWeight: 500, color: '#0E1726', textAlign: 'left' }}>{s.name}</button>
                        <span className="muted" style={{ fontSize: 12 }}>{s.code} · {floorLabel(s.floor)}</span>
                      </span>
                    </td>
                    <td className="num" data-l="Capacité">{s.capacity}</td>
                    <td className="num muted c-dur" data-l="Durées" style={{ fontSize: 13 }}>{durations(s)}</td>
                    <td data-l={device && 'Boîtier'}>{device ? <span className="num muted" style={{ fontSize: 13 }}>{device.id}</span> : pairButton(s)}</td>
                    <td>
                      <span style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                        {status(s, device)}
                        {booking(s.current_reservation) && <span className="muted" style={{ fontSize: 12 }}>{booking(s.current_reservation)}</span>}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {!rows.length && <p className="muted" style={{ margin: 0, padding: '28px 20px', textAlign: 'center' }}>Aucun espace ne correspond à « {q.trim()} ».</p>}
      </section>

      <aside ref={aside} className="card fade" key={cur.id} aria-labelledby="sp-h" style={{ overflow: 'hidden', position: 'sticky', top: 20 }}>
        <div style={{ padding: '18px 20px 0', display: 'flex', flexDirection: 'column', gap: 4 }}>
          <span className="lbl">{SPACE_TYPES[cur.type]}</span>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <h2 id="sp-h" style={{ fontSize: 18 }}>{cur.name}</h2>
            <Button onClick={() => setForm(cur)} aria-label={`Modifier ${cur.name}`}>Modifier</Button>
          </div>
          <span style={{ marginTop: 4 }}>{status(cur, deviceOf[cur.id])}</span>
        </div>
        <div role="tablist" aria-label="Fiche" style={{ ...tabBar(18, 20), marginTop: 14 }}>
          {[['details', 'Détails'], ['box', 'Boîtier'], ['history', 'Historique']].map(([k, label]) => (
            <button key={k} type="button" role="tab" id={`tab-${k}`} aria-selected={tab === k} aria-controls="sp-panel"
              onClick={() => setTab(k)} style={tabStyle(tab === k)}>{label}</button>
          ))}
        </div>
        <div role="tabpanel" id="sp-panel" aria-labelledby={`tab-${tab}`}>
          {tab === 'details' ? (
            <dl className="fade" style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 110px) minmax(0, 1fr)', gap: '10px 12px', margin: 0, padding: '16px 20px 20px', fontSize: 13 }}>
              <dt className="muted">Description</dt><dd style={{ margin: 0 }}>{cur.description || 'Aucune'}</dd>
              <dt className="muted">Étage</dt><dd style={{ margin: 0 }}>{floorLabel(cur.floor)}</dd>
              <dt className="muted">Capacité</dt><dd className="num" style={{ margin: 0 }}>{cur.capacity}</dd>
              <dt className="muted">Équipements</dt><dd style={{ margin: 0 }}>{cur.equipment?.join(', ') || 'Aucun'}</dd>
              <dt className="muted">Durées</dt><dd className="num" style={{ margin: 0 }}>{durations(cur)}</dd>
              <dt className="muted">Boîtier</dt>
              <dd className="num" style={{ margin: 0, overflowWrap: 'anywhere' }}>
                {deviceOf[cur.id]
                  ? <Link to={`/admin/devices?id=${encodeURIComponent(deviceOf[cur.id].id)}`}>{deviceOf[cur.id].id} · {DEVICE_STATES[deviceState(deviceOf[cur.id])][0]}</Link>
                  : pairButton(cur)}
              </dd>
              {booking(cur.current_reservation) && <><dt className="muted">En cours</dt><dd style={{ margin: 0 }}>{booking(cur.current_reservation)}</dd></>}
            </dl>
          ) : tab === 'box' ? (deviceOf[cur.id]
            ? <div className="box-flat"><BoxPanel key={deviceOf[cur.id].id} deviceId={deviceOf[cur.id].id} device={deviceOf[cur.id]} onChanged={refresh} /></div>
            : (
              <div className="fade" style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: '16px 20px 20px', fontSize: 13 }}>
                <b style={{ fontSize: 14, fontWeight: 500 }}>Pas de boîtier</b>
                {!!free.length && (
                  <div style={{ display: 'flex', gap: 8 }}>
                    <select className="input" aria-label="Boîtier à associer" value={chosen} onChange={(e) => setPick(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
                      {free.map((i) => <option key={i.device_id} value={i.device_id}>{i.device_id}</option>)}
                    </select>
                    <Button busy={busy} onClick={() => attach(chosen, cur.id)}>Associer</Button>
                  </div>
                )}
                <span className="muted">Scannez l’étiquette du boîtier</span>
              </div>
            )) : <History key={cur.id} space={cur} />}
        </div>
      </aside>
    </div>
  )

  return (
    <>
      {header}
      <div role="tablist" aria-label="Salles et bulles" style={tabBar(22)}>
        {[['add', 'Ajouter un espace'], ['edit', 'Modifier et régler']].map(([k, label]) => (
          <button key={k} type="button" role="tab" id={`page-${k}`} aria-selected={pageTab === k} aria-controls="page-panel"
            onClick={() => setPageTab(k)} style={{ ...tabStyle(pageTab === k), fontSize: 14 }}>
            {label}{k === 'edit' && <span className="num" style={{ color: '#8A94A3', marginLeft: 6 }}>{spaces.length}</span>}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="page-panel" aria-labelledby={`page-${pageTab}`} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {pageTab === 'add' ? (
          <AddTab spaces={spaces} free={free} device={inst && !inst.space_id ? device : ''} unprepared={!!inst && !inst.space_id && !inst.control_ready} deviceOf={deviceOf} settings={data.settings} known={known}
            busy={busy} onAttach={attach} onSaved={land} />
        ) : waiting ? <Loader label="Chargement de l’espace" /> : (
          <>
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
              <Seg role="group" aria-label="Type d’espace">
                {[['meeting_room', 'Salles de réunion'], ['individual_booth', 'Bulles individuelles']].map(([t, label]) => (
                  <button key={t} type="button" aria-pressed={type === t} onClick={() => { setType(t); setSelId(null) }}>
                    {label} <span className="num" style={{ color: '#8A94A3', marginLeft: 2 }}>{spaces.filter((s) => s.type === t).length}</span>
                  </button>
                ))}
              </Seg>
              <div style={{ position: 'relative', marginLeft: 'auto', maxWidth: '100%' }}>
                <Icon d={ICONS.search} style={{ position: 'absolute', left: 10, top: 10, color: '#8A94A3' }} />
                <input className="input" type="search" placeholder="Rechercher" aria-label="Rechercher un espace" value={q}
                  onChange={(e) => setQ(e.target.value)} style={{ width: 220, maxWidth: '100%', paddingLeft: 34 }} />
              </div>
            </div>
            {edit}
          </>
        )}
      </div>
      {drawer}
    </>
  )
}

// « Ajouter un espace »: a scanned box first asks where it goes (existing space or new one), then shows that branch.
function AddTab({ spaces, free, device, unprepared, deviceOf, settings, known, busy, onAttach, onSaved }) {
  const box = free.some((i) => i.device_id === device) ? device : '' // the scanned box; drops out once attached
  const [mode, setMode] = useState(null) // null = choice step
  const [target, setTarget] = useState(null)
  const step = box ? mode : 'new'
  const empty = spaces.filter((s) => !deviceOf[s.id]).length
  const cards = [
    ['existing', 'Dans un espace existant', empty ? `${empty} espace${empty > 1 ? 's' : ''} sans boîtier` : 'Aucun espace sans boîtier', 'M4 21V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v16M2 21h20M9 21v-5h6v5M9 8h.01M15 8h.01M9 12h.01M15 12h.01', !empty],
    ['new', 'Créer un nouvel espace', 'Photo ou saisie, puis réglages du boîtier', 'M12 5v14M5 12h14'],
  ]
  return (
    <div className="cols" style={{ display: 'grid', gridTemplateColumns: box ? 'minmax(0, 1.15fr) minmax(0, 1fr)' : 'minmax(0, 1fr)', gap: 16, alignItems: 'start' }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
        {box && !step && (
          <>
            <h2 style={{ fontSize: 22 }}>Où installer ce boîtier ?</h2>
            {cards.map(([m, title, sub, d, off]) => (
              <button key={m} type="button" className="card" disabled={off} onClick={() => setMode(m)}
                style={{ width: '100%', minHeight: 76, padding: 16, display: 'flex', alignItems: 'center', gap: 14, font: 'inherit', color: off ? '#8A94A3' : 'inherit', textAlign: 'left', cursor: off ? 'default' : 'pointer' }}>
                <span aria-hidden="true" style={{ width: 40, height: 40, borderRadius: 8, background: '#EEF1F5', display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none' }}><Icon d={d} /></span>
                <span style={{ display: 'flex', flexDirection: 'column', gap: 3, flex: 1, minWidth: 0 }}>
                  <span style={{ fontSize: 16, fontWeight: 500 }}>{title}</span>
                  <span className="muted" style={{ fontSize: 13 }}>{sub}</span>
                </span>
                <Icon d="M9 5l7 7-7 7" size={18} />
              </button>
            ))}
            <p className="muted" style={{ margin: 0, fontSize: 13, lineHeight: 1.5 }}>Pour remplacer le boîtier d’une salle déjà équipée, détachez d’abord l’ancien.</p>
          </>
        )}
        {box && step && (
          <button type="button" onClick={() => setMode(null)} style={{ alignSelf: 'flex-start', minHeight: 38, border: 0, background: 'none', color: '#1E56D6', font: 'inherit', fontWeight: 500, display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
            <Icon d="M15 5l-7 7 7 7" size={16} />Changer de choix
          </button>
        )}
        {box && step === 'existing' && (
          <section className="card rows" aria-labelledby="att-h">
            <div style={{ padding: '18px 16px 14px' }}>
              <h2 id="att-h" style={{ fontSize: 17 }}>Choisir l’espace</h2>
              <span className="muted" style={{ fontSize: 13 }}>Le boîtier {box} rejoint l’espace choisi.</span>
            </div>
            <div role="radiogroup" aria-labelledby="att-h">
              {spaces.toSorted((a, b) => !!deviceOf[a.id] - !!deviceOf[b.id] || byName(a, b)).map((s) => {
                const taken = !!deviceOf[s.id] // the FM detaches the current box first
                return (
                  <label key={s.id} className="hl" aria-disabled={taken || undefined}
                    style={{ gridTemplateColumns: '18px minmax(0, 1fr)', cursor: taken ? 'default' : 'pointer', color: taken ? '#8A94A3' : undefined }}>
                    <input type="radio" name="att-space" disabled={taken} checked={target === s.id} onChange={() => setTarget(s.id)} style={{ width: 18, height: 18, margin: 0 }} />
                    <span style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.4 }}>
                      <span style={{ fontWeight: 500 }}>{s.name}</span>
                      {taken ? <span style={{ fontSize: 12 }}>Détachez d’abord le boîtier actuel</span>
                        : <span style={{ fontSize: 12, color: '#8A94A3' }}>{s.code} · {floorLabel(s.floor)} · {SPACE_TYPES[s.type]}</span>}
                    </span>
                  </label>
                )
              })}
              {!spaces.length && <p className="muted hl" style={{ margin: 0 }}>Aucun espace pour l’instant.</p>}
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', padding: '14px 16px', borderTop: '1px solid #EEF1F5' }}>
              <Button variant="p" disabled={!target} busy={busy} onClick={() => onAttach(box, target)}>Associer le boîtier</Button>
            </div>
          </section>
        )}
        {unprepared && <p className="muted" role="status" style={{ margin: 0 }}>Ce boîtier doit être préparé par OptiSpace.</p>}
        {/* Hidden, not unmounted: going back to the choice keeps what the FM typed. */}
        <div hidden={step !== 'new' || unprepared}>
          <SpaceForm space={{ type: 'meeting_room' }} settings={settings} known={known} embedded submitLabel="Enregistrer l’espace" onSaved={(s) => onSaved(s, !!box)}
            saveRequest={box ? (b) => api.post(`/installations/${encodeURIComponent(box)}/space`, b) : undefined} />
        </div>
      </div>
      {box && (
        <div className="card box-flat" style={{ overflow: 'hidden' }}>
          <BoxPanel key={box} deviceId={box} pending />
        </div>
      )}
    </div>
  )
}

const KIND = { no_show: 'Absence au début du créneau', early_departure: 'Départ anticipé' }
const OUTCOME = {
  pending: 'en cours',
  presence_detected: 'présence détectée, réservation conservée',
  released: 'réservation libérée',
  release_blocked: 'libération bloquée, présence à vérifier',
  cancelled: 'réservation annulée',
}

function reservationStatus(r, now) {
  if (r.status === 'cancelled') return 'Annulée'
  if (r.status === 'released') return `Libérée à ${fmtTime(r.released_at)}`
  return Date.parse(r.end_at) <= now ? 'Terminée' : Date.parse(r.start_at) <= now ? 'En cours' : 'À venir'
}

// Positioned colored spans over [lo, hi[ on a grey track.
function Band({ items, lo, hi }) {
  return (
    <div style={{ position: 'relative', height: 14, borderRadius: 4, background: '#F1F3F6', overflow: 'hidden' }}>
      {items.filter(([a, b]) => b > lo && a < hi).map(([a, b, color], i) => (
        <span key={i} style={{ position: 'absolute', top: 0, bottom: 0, background: color, left: `${((Math.max(a, lo) - lo) / (hi - lo)) * 100}%`, width: `${((Math.min(b, hi) - Math.max(a, lo)) / (hi - lo)) * 100}%` }} />
      ))}
    </div>
  )
}

const Swatch = ({ color, children }) => (
  <span className="st" style={{ fontSize: 12, color: '#5B6676' }}><span style={{ width: 10, height: 10, borderRadius: 2, background: color }} />{children}</span>
)

// Historique tab: one Paris day of GET /spaces/{id}/history, as a timeline and a list.
function History({ space }) {
  const [date, setDate] = useState(() => toParis(new Date()).date)
  const next = new Date(Date.parse(date) + 864e5).toISOString().slice(0, 10)
  const fetchDay = useCallback(async () => {
    const q = new URLSearchParams({ from: fromParis(date, '00:00').toISOString(), to: fromParis(next, '00:00').toISOString() })
    return { date, ...(await api.get(`/spaces/${space.id}/history?${q}`)) }
  }, [space.id, date, next])
  // ponytail: a day of 10 s observations is heavy, hence 60 s; add a summary endpoint if it hurts.
  const { data, error } = usePolling(fetchDay, 60000)

  let body
  if (error && data?.date !== date) body = <p className="muted" style={{ margin: 0, fontSize: 13 }}>{errorText(error)}</p>
  else if (data?.date !== date) body = <Loader label="Chargement de l’historique" />
  else {
    const now = Date.now()
    const day0 = +fromParis(date, '00:00')
    const day1 = +fromParis(next, '00:00')
    const reservations = (data.reservations ?? []).toSorted((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at))
    const episodes = data.episodes ?? []
    const booked = reservations.filter((r) => r.status !== 'cancelled').map((r) => [Date.parse(r.start_at), Date.parse(r.released_at ?? r.end_at), '#9DB8EE'])
    const absent = episodes.map((e) => [Date.parse(e.opened_at), Date.parse(e.closed_at ?? e.deadline_at), '#F2C59A'])
    const present = presenceSpans(data.observations ?? []).map(([a, b]) => [a, b, '#1E56D6'])
    const all = [...booked, ...absent, ...present]
    // Working hours by default, widened to whole hours around the day's events.
    const lo = Math.max(day0, Math.min(day0 + 8 * H, ...all.map(([a]) => Math.floor(a / H) * H)))
    const hi = Math.min(day1, Math.max(day0 + 19 * H, ...all.map(([, b]) => Math.ceil(b / H) * H)))
    const label = (t) => (t >= day1 ? '24:00' : fmtTime(t))

    body = (
      <>
        <div aria-hidden="true" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <Band items={[...booked, ...absent]} lo={lo} hi={hi} />
          <Band items={present} lo={lo} hi={hi} />
          <div className="num" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: '#8A94A3' }}>
            <span>{label(lo)}</span><span>{label((lo + hi) / 2)}</span><span>{label(hi)}</span>
          </div>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px' }}>
          <Swatch color="#9DB8EE">Réservée</Swatch><Swatch color="#F2C59A">Épisode d’absence</Swatch><Swatch color="#1E56D6">Présence détectée</Swatch>
        </div>
        {!reservations.length && (
          <p className="muted" style={{ margin: 0, fontSize: 12, lineHeight: 1.45 }}>
            {present.length ? 'Aucune réservation ce jour-là ; la présence détectée apparaît sur la frise.' : 'Aucun événement ce jour-là. Les présences, réservations et épisodes d’absence apparaîtront ici.'}
          </p>
        )}
        <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 12 }}>
          {reservations.map((r) => (
            <li key={r.id} style={{ display: 'flex', gap: 10 }}>
              <span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: '50%', marginTop: 5, flex: 'none', background: r.status === 'cancelled' ? '#C9D0DA' : r.status === 'released' ? '#D9771F' : '#1E56D6' }} />
              <span style={{ display: 'flex', flexDirection: 'column', gap: 2, flex: 1 }}>
                <span style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                  <span style={{ fontSize: 13, fontWeight: 500 }}>{r.booker_name ? `Réservation de ${r.booker_name}` : 'Réservation'}</span>
                  <span className="num muted" style={{ fontSize: 12 }}>{fmtTime(r.start_at)} à {fmtTime(r.end_at)}</span>
                </span>
                <span style={{ fontSize: 12, fontWeight: 500, color: '#3A4555' }}>{reservationStatus(r, now)}</span>
                {episodes.filter((e) => e.reservation_id === r.id).map((e) => (
                  <span key={e.id ?? e.opened_at} className="muted" style={{ fontSize: 12, lineHeight: 1.45 }}>
                    {KIND[e.kind] ?? 'Absence'} à {fmtTime(e.opened_at)} : {OUTCOME[e.outcome] ?? e.outcome}
                    {e.outcome === 'pending' && e.deadline_at && `, libération prévue à ${fmtTime(e.deadline_at)}`}.
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ol>
      </>
    )
  }

  return (
    <div className="fade" style={{ padding: '16px 20px 20px', display: 'flex', flexDirection: 'column', gap: 12 }}>
      <label className="field"><span className="lbl">Jour</span>
        <input className="input" type="date" required value={date} max={toParis(new Date()).date}
          onChange={(e) => e.target.value && setDate(e.target.value)} style={{ width: '100%' }} />
      </label>
      {body}
    </div>
  )
}

// Create/edit drawer. f.min/max_duration_min hold the overrides sent: null follows the type's default (Paramètres).
export function SpaceForm({ space, settings, known, onClose, onSaved, onDeleted, embedded = false, saveRequest, submitLabel = 'Enregistrer', boxId }) {
  const ref = useRef(null)
  const fileRef = useRef(null)
  const [analysing, setAnalysing] = useState(false)
  const [aiNote, setAiNote] = useState(false)
  const [extra, setExtra] = useState('')
  const alive = useRef(true) // a draft that lands after the drawer closed is dropped
  const isNew = !space.id
  const [f, setF] = useState(() => ({
    name: space.name ?? '', type: space.type, description: space.description ?? '',
    capacity: space.capacity ?? (space.type === 'individual_booth' ? 1 : 6), floor: space.floor ?? 0, equipment: space.equipment ?? [],
    min_duration_min: space.min_duration_override ?? null, max_duration_min: space.max_duration_override ?? null, is_active: space.is_active ?? true,
  }))
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [deleting, setDeleting] = useState(null) // null, 'ask' or 'busy'
  const close = () => embedded ? onClose?.() : ref.current.close() // fires onClose, like Escape
  const set = (patch) => { setF({ ...f, ...patch }); setErr('') }

  useEffect(() => { alive.current = true; if (!embedded && !ref.current.open) ref.current.showModal(); return () => { alive.current = false } }, [])

  const [dMin, dMax] = TYPE_KEYS[f.type].map((k) => settings[k])
  const [mMin, mMax] = TYPE_KEYS.meeting_room.map((k) => settings[k])
  const [min, max] = [f.min_duration_min ?? dMin, f.max_duration_min ?? dMax]
  const custom = f.min_duration_min != null || f.max_duration_min != null

  async function fromPhoto(e) {
    const file = e.target.files[0]
    e.target.value = '' // lets the same photo be picked again
    if (!file) return
    setAnalysing(true)
    try {
      let image
      try { image = await photoBase64(file) } catch { return toast('Photo illisible : essayez une photo JPEG ou PNG.', 'err') }
      // The backend rejects more than 50 names or names over 50 characters.
      const d = await api.post('/ai/space-draft', { image, equipment: known.filter((k) => k.length <= 50).slice(0, 50) })
      if (!alive.current) return
      setF((cur) => {
        const spell = (n) => [...known, ...cur.equipment].find((k) => fold(k) === fold(n)) ?? n
        return { ...cur, type: d.type, capacity: d.capacity, description: d.description, equipment: [...new Set([...cur.equipment, ...d.equipment.map(spell)])] }
      })
      setAiNote(true); setErr('')
    } catch (e2) {
      if (alive.current) toast(errorText(e2), 'err')
    } finally {
      if (alive.current) setAnalysing(false)
    }
  }

  function addExtra() {
    const v = extra.trim()
    if (!v) return
    const name = [...known, ...f.equipment].find((k) => fold(k) === fold(v)) ?? v
    if (!f.equipment.includes(name)) set({ equipment: [...f.equipment, name] })
    setExtra('')
  }

  async function save(e) {
    e.preventDefault()
    if (!f.name.trim()) return setErr('Donnez un nom à l’espace.')
    if (min > max) return setErr('La durée minimum doit être inférieure ou égale à la durée maximum.')
    setBusy(true)
    try {
      const body = { ...f, name: f.name.trim(), capacity: Number(f.capacity) }
      const saved = await (saveRequest ? saveRequest(body) : isNew ? api.post('/spaces', body) : api.patch(`/spaces/${space.id}`, body))
      toast(isNew ? 'Espace ajouté.' : 'Espace mis à jour.')
      onSaved(saved ?? { ...space, ...body })
      setBusy(false)
    } catch (e2) {
      // The only conflict on a space is its unique name.
      setErr(e2.code === 'SPACE_NAME_TAKEN' ? 'Un espace porte déjà ce nom.' : errorText(e2))
      setBusy(false)
    }
  }

  async function remove() {
    setDeleting('busy')
    try {
      await api.del(`/spaces/${space.id}`)
      toast(`${space.name} supprimé.`)
      onDeleted()
    } catch (e2) {
      toast(errorText(e2), 'err')
      setDeleting(null)
    }
  }

  const title = isNew ? 'Ajouter un espace' : 'Modifier l’espace'
  const Frame = embedded ? 'section' : 'dialog'
  return (
    <Frame ref={ref} className={embedded ? "card installation-form" : `drawer drawer-wide${boxId ? ' drawer-box' : ''}`} aria-labelledby="sf-h" onClose={embedded ? undefined : onClose}>
      <form className="drawer-form" onSubmit={save}>
        <div className="drawer-h">
          <h2 id="sf-h" style={{ fontSize: 17 }}>{title}</h2>
          {!embedded && <button type="button" className="btn btn-g icon-btn" style={{ width: 32, height: 32 }} aria-label="Fermer" onClick={close}><Icon d={ICONS.close} /></button>}
        </div>
        <div className="drawer-b">
          {isNew && <div className="photo-card">
            <input ref={fileRef} type="file" accept="image/*" hidden onChange={fromPhoto} />
            <svg className="photo-illu" viewBox="0 0 180 130" role="img" aria-label="Salle de réunion illustrée">
              <rect x="2" y="2" width="176" height="126" rx="10" fill="#fff" />
              <rect x="10" y="10" width="160" height="110" rx="5" fill="#DCE5EE" />
              <rect x="10" y="88" width="160" height="32" fill="#B9C7D4" />
              <g fill="#F4F8FB">{[20, 45, 70].flatMap((x) => [20, 41].map((y) => <rect key={`${x}-${y}`} x={x} y={y} width="22" height="18" rx="1" />))}</g>
              <rect x="110" y="26" width="44" height="28" rx="3" fill="#3B4C66" />
              <path d="M92 72h62l-6 8H98z" fill="#C2865A" />
              <rect x="102" y="80" width="5" height="26" fill="#3F5068" /><rect x="141" y="80" width="5" height="26" fill="#3F5068" />
              <rect x="88" y="88" width="12" height="7" rx="2" fill="#5A6B82" /><rect x="146" y="88" width="12" height="7" rx="2" fill="#5A6B82" />
              <path d="M28 98c0-12 4-22 9-28M30 96c-6-8-10-12-14-13M34 92c4-8 9-11 13-11" stroke="#5E8C61" strokeWidth="3" fill="none" strokeLinecap="round" />
              <path d="M24 98h16l-2 12H26z" fill="#F4F8FB" />
            </svg>
            <div>
              <small><Icon d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z" size={14} />Moins de saisie</small>
              <h3>Commencez par une photo.</h3>
              <p>Capacité, équipements et description proposés à partir de la salle.</p>
              <Button onClick={() => fileRef.current.click()} disabled={analysing}><Icon d="M4 8h3l2-3h6l2 3h3v11H4zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z" />{analysing ? 'Analyse de la photo…' : 'Prendre ou choisir une photo'}</Button>
              <p className="fine">Évitez les personnes dans le cadre : la photo est envoyée à Anthropic et n’est pas conservée.</p>
            </div>
          </div>}
          {aiNote && <span role="status" style={{ fontSize: 13, lineHeight: 1.45, color: '#B45309' }}>Proposé par l’IA à partir de la photo : vérifiez avant d’enregistrer.</span>}
          <label className="field"><span className="lbl">Nom</span>
            <input className="input" value={f.name} maxLength={80} placeholder="Ex. Cervin" aria-invalid={err && !f.name.trim() ? true : undefined}
              onChange={(e) => set({ name: e.target.value })} style={{ width: '100%', borderColor: err && !f.name.trim() ? '#D63F45' : undefined }} />
          </label>
          <div className="field" role="group" aria-labelledby="sf-type">
            <span className="lbl" id="sf-type">Type</span>
            <div className="type-btns">
              {[['meeting_room', 'Salle de réunion', `Plusieurs personnes, durée par défaut ${fmtDuration(mMin)} à ${fmtDuration(mMax)}`],
                ['individual_booth', 'Bulle individuelle', 'Une personne, appels et travail au calme']].map(([t, label, hint]) => (
                <button key={t} type="button" aria-pressed={f.type === t} onClick={() => set({ type: t })}>
                  <b>{label}</b><small>{hint}</small>
                </button>
              ))}
            </div>
          </div>
          <div className="pair">
            <label className="field"><span className="lbl">Capacité</span>
              <input className="input num" type="number" min={1} step={1} required value={f.capacity}
                onChange={(e) => set({ capacity: e.target.value })} style={{ width: '100%' }} />
            </label>
            <label className="field"><span className="lbl">Étage</span>
              <select className="input" value={f.floor} onChange={(e) => set({ floor: Number(e.target.value) })} style={{ width: '100%' }}>
                {[...new Set([...FLOORS, f.floor])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{floorLabel(n)}</option>)}
              </select>
            </label>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, minHeight: 38 }}>
            <button type="button" role="switch" className="tog" aria-checked={f.is_active} aria-label="Ouvert à la réservation"
              style={{ background: f.is_active ? '#1E56D6' : '#C9D0DA', flex: 'none' }} onClick={() => set({ is_active: !f.is_active })}><span /></button>
            <span style={{ display: 'flex', flexDirection: 'column', cursor: 'pointer', flex: 1, minHeight: 38, justifyContent: 'center' }} onClick={() => set({ is_active: !f.is_active })}>
              <span style={{ fontWeight: 500 }}>Ouvert à la réservation</span>
              <span className="muted" style={{ fontSize: 12 }}>Décochez pour fermer la salle sans la supprimer.</span>
            </span>
          </div>
          {!f.is_active && <span className="muted" style={{ fontSize: 12, lineHeight: 1.45, marginTop: -6 }}>Un espace hors service n’apparaît plus dans la recherche et n’accepte plus de réservation. Les réservations existantes sont conservées.</span>}
          <label className="field"><span className="lbl">Description</span>
            <textarea className="input" rows={2} value={f.description} onChange={(e) => set({ description: e.target.value })}
              style={{ width: '100%', height: 'auto', padding: '10px 12px', lineHeight: 1.5, resize: 'vertical' }} />
          </label>
          <div className="field" role="group" aria-labelledby="sf-eq">
            <span className="lbl" id="sf-eq">Équipements</span>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {[...new Set([...known, ...f.equipment])].map((e) => {
                const on = f.equipment.includes(e)
                return (
                  <button key={e} type="button" className="chip" aria-pressed={on} onClick={() => set({ equipment: on ? f.equipment.filter((x) => x !== e) : [...f.equipment, e] })}>
                    {e}{!known.includes(e) && <span style={{ color: '#B45309' }}>&nbsp;· nouveau</span>}
                  </button>
                )
              })}
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <input className="input" value={extra} maxLength={50} placeholder="Autre équipement…" aria-label="Autre équipement" style={{ flex: 1, minWidth: 0 }}
                onChange={(e) => setExtra(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (!e.nativeEvent.isComposing && e.keyCode !== 229) addExtra() } }} />
              <Button onClick={addExtra}>Ajouter</Button>
            </div>
          </div>
          <div role="group" aria-labelledby="sf-dur" style={{ display: 'flex', flexDirection: 'column', gap: 8, padding: '12px 14px', borderRadius: 8, background: '#F8F9FB', border: '1px solid #EEF1F5' }}>
            <span style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <span className="lbl" id="sf-dur">Durées de réservation</span>
              <span className="muted" style={{ fontSize: 12 }}>Par défaut : {fmtDuration(dMin)} à {fmtDuration(dMax)}</span>
            </span>
            <div className="pair">
              {[['min_duration_min', 'Minimum', min], ['max_duration_min', 'Maximum', max]].map(([key, label, v]) => (
                <span key={key} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ fontSize: 13, minWidth: 64 }}>{label}</span>
                  <Stepper label={`Durée ${label.toLowerCase()}`} value={v} text={fmtDuration(v)} step={5} min={5} max={480} onChange={(x) => set({ [key]: x })} />
                </span>
              ))}
            </div>
            {custom
              ? <button type="button" className="link" style={{ alignSelf: 'flex-start' }} onClick={() => set({ min_duration_min: null, max_duration_min: null })}>Revenir aux durées par défaut</button>
              : <span className="muted" style={{ fontSize: 12 }}>Durées par défaut, réglables dans Paramètres.</span>}
          </div>
          <span role="alert" style={{ fontSize: 13, color: '#B4232A' }}>{err}</span>
        </div>
        <div className="drawer-f">
          {!isNew && onDeleted && <Button variant="g" style={{ marginRight: 'auto', color: '#B4232A' }} onClick={() => setDeleting('ask')}>Supprimer</Button>}
          {!embedded && <Button onClick={close}>Annuler</Button>}
          <Button variant="p" type="submit" busy={busy}>{submitLabel}</Button>
        </div>
      </form>
      {onDeleted && <ConfirmDialog open={!!deleting} danger title={`Supprimer ${space.name} ?`} confirmLabel="Supprimer définitivement"
        busy={deleting === 'busy'} onConfirm={remove} onCancel={() => setDeleting(null)}>
        L’espace et tout son historique (réservations passées, mesures) sont effacés, sans retour possible. Son boîtier reste à votre entreprise, prêt à être associé ailleurs. Impossible tant que des réservations sont à venir.
      </ConfirmDialog>}
      {/* Outside the form: the Wi-Fi dialog has its own form, and box settings apply at once, not on Enregistrer. */}
      {boxId && !embedded && <aside className="drawer-side" aria-labelledby="sf-box-h">
        <div className="drawer-h"><h2 id="sf-box-h" style={{ fontSize: 17 }}>Boîtier</h2><span className="num muted" style={{ fontSize: 13 }}>{boxId}</span></div>
        <div className="drawer-side-b box-flat">
          <p className="note">Ces réglages sont envoyés directement au boîtier.</p>
          <BoxControls deviceId={boxId} />
        </div>
      </aside>}
    </Frame>
  )
}
