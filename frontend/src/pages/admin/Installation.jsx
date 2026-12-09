import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { api } from '../../api.js'
import { DEVICE_STATES, deviceState, errorText } from '../../messages.js'
import { usePolling } from '../../usePolling.js'
import { Button } from '../../ui/Button.jsx'
import { ConfirmDialog } from '../../ui/ConfirmDialog.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { Icon, ICONS } from '../../ui/Icon.jsx'
import { LiveDot } from '../../ui/motion.jsx'
import { PageHeader } from '../../ui/Shell.jsx'
import { toast } from '../../ui/Toast.jsx'
import './installation.css'

const pathFor = id => `/installations/${encodeURIComponent(id)}`
const distance = (gate, cm) => `${(gate * cm / 100).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} m`
const COMMAND_STATUS = { pending: 'En attente…', running: 'Application en cours…',
  succeeded: 'Réglages mis à jour.', expired: 'Délai dépassé. Réessayez.', failed: 'Le réglage a échoué.' }
const STEPS = ['Wi-Fi', 'Portée', 'Desceller']
const remoteUp = (d, stale) => d.online && !stale && d.control_ready
function radarIds(device) {
  if (device.radar_count) return Array.from({ length: device.radar_count }, (_, i) => i + 1)
  return [...new Set([1, ...device.radar_ids, ...Object.keys(device.radar_configs).map(Number),
    ...device.radar_read_required])].sort()
}
const UNAVAILABLE = 'Contrôle à distance indisponible'

// Dot + label of a deviceState key; the Spaces list and sheet use it too, so a box reads the same everywhere.
export const BoxState = ({ state }) => (
  <span className="st box-state"><LiveDot color={DEVICE_STATES[state][1]} quiet={state !== 'active'} />{DEVICE_STATES[state][0]}</span>
)

// Desceller button + confirmation; also used when the box has no remote control.
function Unseal({ deviceId, onDone }) {
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  async function unseal() {
    setBusy(true)
    try { await api.post(`/devices/${encodeURIComponent(deviceId)}/unseal`, { confirm: true }); setConfirm(false); toast('Boîtier actif. Il mesure la présence.'); onDone() }
    catch (e) { toast(errorText(e), 'err') }
    finally { setBusy(false) }
  }
  return <section className="card installation-pad"><div className="actions">
    <Button variant="p" onClick={() => setConfirm(true)}>Desceller</Button></div>
    <ConfirmDialog open={confirm} title="Desceller le boîtier ?" confirmLabel="Desceller" busy={busy} onConfirm={unseal} onCancel={() => setConfirm(false)}>
      <p className="muted">Le boîtier mesurera la présence dans la salle.</p></ConfirmDialog></section>
}

// Remote-control panel of one prepared box; `device` is its GET /devices entry, shown when control is not enabled.
export function BoxPanel({ deviceId, device, onChanged, pending = false }) {
  const load = useCallback(() => api.get(pathFor(deviceId)), [deviceId])
  const { data: d, error, refresh } = usePolling(load, 3000)
  if (!d || d.device_id !== deviceId) {
    if (error?.status !== 404) return error ? <p role="alert" className="note">{errorText(error)}</p> : <Loader label="Recherche du boîtier" />
    return <div className="installation-stack">
      {device && <section className="card installation-pad"><div className="installation-title"><b>{deviceId}</b><BoxState state={deviceState(device)} /></div></section>}
      {device?.space && device.seal === 'sealed' && <Unseal deviceId={deviceId} onDone={() => onChanged?.()} />}
      <p className="note">Contrôle à distance non activé : à préparer par OptiSpace</p></div>
  }
  const stale = !!error
  const state = deviceState({ online: d.telemetry_online, seal: d.seal, space: d.space_id })
  const rangesRead = radarIds(d).every(id => d.radar_ids.includes(id) && d.radar_configs[id] && !d.radar_read_required.includes(id))
  const step = !d.online ? 0 : d.space_id && d.seal !== 'sealed' ? 3 : rangesRead ? 2 : 1
  return <div className="installation-stack">
    {stale && <p role="alert" className="note">Actualisation interrompue : les dernières données affichées peuvent être périmées.</p>}
    <section className="card installation-pad"><div className="installation-title"><b>{d.device_id}</b>
      <BoxState state={state} /></div>
      <ol className="box-steps" aria-label="Étapes de mise en service">{STEPS.map((label, i) => <li key={label} aria-current={i === step ? 'step' : undefined} className={i < step ? 'is-done' : i === step ? 'is-now' : ''}>
        <span aria-hidden="true">{i < step ? '✓' : i + 1}</span>{label}{pending && i === 2 && ' (après enregistrement)'}{i < step && <span className="sr-only"> (fait)</span>}</li>)}</ol>
      {!remoteUp(d, stale) && <p role="status" className="muted box-off">{UNAVAILABLE}</p>}</section>
    <Connection device={d} stale={stale} refresh={refresh} />
    <Radar key={deviceId} device={d} stale={stale} refresh={refresh} />
    {d.space_id && d.seal === 'sealed' && <Unseal deviceId={deviceId} onDone={() => { refresh(); onChanged?.() }} />}
  </div>
}

// Wi-Fi and radar only, for pages that already show the box header (Boîtiers). Commands go straight to the box.
export function BoxControls({ deviceId }) {
  const load = useCallback(() => api.get(pathFor(deviceId)), [deviceId])
  const { data: d, error, refresh } = usePolling(load, 3000)
  if (!d || d.device_id !== deviceId) {
    if (error?.status === 404) return <p className="note">Contrôle à distance non activé : à préparer par OptiSpace</p>
    return error ? <p role="alert" className="note">{errorText(error)}</p> : <Loader label="Recherche du boîtier" />
  }
  const stale = !!error
  return <div className="installation-stack">
    {!remoteUp(d, stale) && <p role="status" className="note">{UNAVAILABLE}</p>}
    <Connection device={d} stale={stale} refresh={refresh} />
    <Radar key={deviceId} device={d} stale={stale} refresh={refresh} />
  </div>
}

const AUDIO_STATUS = {
  identify: { pending: 'Sonnerie en attente du boîtier…', running: 'Identification en cours…', succeeded: 'Sonnerie terminée.' },
  test_detection: { pending: 'Test en attente du boîtier…', running: 'Test de 30 s en cours. Entrez dans la zone pour entendre le bip.', succeeded: 'Test de détection terminé.' },
}

function CommandFeedback({ command }) {
  if (!command) return null
  const message = command.error_code ? errorText({ code: command.error_code })
    : AUDIO_STATUS[command.kind]?.[command.status]
      ?? (command.status === 'succeeded' && command.kind === 'set_wifi' ? 'Wi-Fi connecté.' : COMMAND_STATUS[command.status])
  return <p className="note" role="status">{message ?? command.status}</p>
}

function WifiSignal({ rssi = -80 }) {
  const strength = rssi >= -55 ? 3 : rssi >= -70 ? 2 : 1
  return <svg className="wifi-signal" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" role="img" aria-label={`Signal ${strength === 3 ? 'fort' : strength === 2 ? 'moyen' : 'faible'}`}>
    <path d="M2 8a15 15 0 0 1 20 0" opacity={strength >= 3 ? 1 : .2} /><path d="M5.5 11.5a10 10 0 0 1 13 0" opacity={strength >= 2 ? 1 : .2} /><path d="M9 15a5 5 0 0 1 6 0" /><circle cx="12" cy="19" r="1" fill="currentColor" stroke="none" />
  </svg>
}

function Connection({ device, stale, refresh }) {
  const [open, setOpen] = useState(false)
  const [ssid, setSsid] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [requestingScan, setRequestingScan] = useState(false)
  const [hidden, setHidden] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const dialog = useRef(null)
  const searched = useRef(false)
  const active = ['pending', 'running'].includes(device.command?.status)
  const online = remoteUp(device, stale)
  const scanning = requestingScan || (device.command?.kind === 'scan_wifi' && active)
  const networks = device.wifi_networks ?? []
  async function scan() {
    setRequestingScan(true)
    try { await api.post(`${pathFor(device.device_id)}/commands`, { kind: 'scan_wifi' }); refresh() }
    catch (err) { if (err.code !== 'COMMAND_IN_PROGRESS') toast(errorText(err), 'err') }
    finally { setRequestingScan(false) }
  }
  useEffect(() => {
    if (!online || active || searched.current) return
    searched.current = true
    if (!device.wifi_scanned_at || Date.now() - new Date(device.wifi_scanned_at).getTime() > 60000) scan()
  }, [online, active, device.wifi_scanned_at])
  useEffect(() => { if (open) dialog.current.showModal() }, [open])
  function choose(ssid, hidden = false) { setSsid(ssid); setHidden(hidden); setPassword(''); setShowPassword(false); setError(''); setOpen(true) }
  async function submit(e) {
    e.preventDefault(); setBusy(true)
    try { await api.post(`${pathFor(device.device_id)}/commands`, { kind: 'set_wifi', ssid, password }); setOpen(false); setPassword(''); refresh() }
    catch (err) { setError(errorText(err)); setPassword('') }
    finally { setBusy(false) }
  }
  return <section className="card installation-pad installation-wifi"><div className="wifi-heading"><div className="wifi-heading-title"><span className="wifi-mark"><WifiSignal rssi={device.wifi_rssi} /></span><div><h2>Wi-Fi</h2></div></div>
    {online && <Button variant="g" busy={scanning} disabled={active || requestingScan} onClick={scan} aria-label="Actualiser les réseaux"><Icon d="M20 7v5h-5M4 17v-5h5M5.5 8a7 7 0 0 1 11.6-2L20 9M4 15l2.9 3A7 7 0 0 0 18.5 16" />{scanning ? 'Recherche…' : 'Actualiser'}</Button>}</div>
    {online ? <>{device.wifi_ssid && !networks.some(n => n.ssid === device.wifi_ssid) && <div className="wifi-current"><span className="muted">Réseau actuel</span><strong>{device.wifi_ssid}</strong></div>}
      <div className="wifi-networks" aria-label="Réseaux Wi-Fi disponibles" aria-busy={scanning}>
        {networks.map(network => <button type="button" className={`wifi-network ${network.ssid === device.wifi_ssid ? 'is-current' : ''}`} key={network.ssid} disabled={active || requestingScan || !device.wifi_change_available || network.security !== 'personal'} onClick={() => choose(network.ssid)}>
          <WifiSignal rssi={network.rssi} /><span className="wifi-network-name">{network.ssid}<small>{network.ssid === device.wifi_ssid ? 'Réseau actuel' : network.security === 'enterprise' ? 'Identifiant requis' : network.security !== 'personal' ? 'Non compatible' : 'Sécurisé'}</small></span>
          <Icon d={network.security === 'open' ? 'M9 5l7 7-7 7' : ICONS.lock} size={16} /><Icon d={network.ssid === device.wifi_ssid ? 'M5 12l4 4 10-10' : 'M9 5l7 7-7 7'} size={16} />
        </button>)}
        {!networks.length && <div className="wifi-empty">{scanning ? 'Recherche des réseaux…' : device.wifi_scanned_at ? 'Aucun réseau trouvé.' : 'Rechercher un réseau à proximité.'}</div>}
      </div>
      <div className="wifi-footer"><Button variant="g" disabled={active || requestingScan || !device.wifi_change_available} onClick={() => choose('', true)}>Réseau masqué</Button><span>2,4 GHz</span></div>
      {!device.wifi_change_available && <p role="status" className="note">Configuration Wi-Fi indisponible.</p>}
      {device.command?.kind === 'scan_wifi' && ['failed', 'expired'].includes(device.command.status) && <p role="status" className="note">Recherche indisponible. Réessayez.</p>}</>
      : <><p className="muted">Alimentez le boîtier. Après 30 s sans Wi-Fi, rejoignez <b>OptiSpace-{device.device_id.slice(-6)}</b> avec le code de l’étiquette.</p><p className="note">Disponible 5 min. Si le réseau a disparu, débranchez et rebranchez le boîtier.</p><div className="actions"><a className="btn btn-p" href="http://192.168.4.1" target="_blank" rel="noopener noreferrer">Configurer le Wi-Fi</a><Button onClick={refresh}>Vérifier</Button></div></>}
    {device.command?.kind === 'set_wifi' && <CommandFeedback command={device.command} />}
    {open && <dialog ref={dialog} className="modal" aria-labelledby="wifi-title" onClose={() => { setOpen(false); setPassword('') }}>
      <form className="installation-stack" onSubmit={submit}><span className="wifi-dialog-icon"><WifiSignal rssi={-40} /></span><h2 id="wifi-title">{hidden ? 'Réseau masqué' : ssid}</h2>
        {hidden && <label className="field">Nom du réseau<input className="input" value={ssid} required maxLength={32} onChange={e => setSsid(e.target.value)} autoComplete="off" /></label>}
        <label className="field">Mot de passe<div className="wifi-password"><input className="input" type={showPassword ? 'text' : 'password'} value={password} required minLength={8} maxLength={63} onChange={e => setPassword(e.target.value)} autoComplete="new-password" autoFocus={!hidden} /><button type="button" aria-label={showPassword ? 'Masquer le mot de passe' : 'Afficher le mot de passe'} aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)}><Icon d={showPassword ? 'M3 3l18 18M10 10a3 3 0 0 0 4 4M6 6a16 16 0 0 0-4 6s4 7 10 7a12 12 0 0 0 5-1M10 5h2c6 0 10 7 10 7a17 17 0 0 1-3 4' : 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0'} /></button></div></label>
        {error && <span role="alert">{error}</span>}<div className="actions"><Button onClick={() => dialog.current.close()}>Annuler</Button><Button type="submit" variant="p" busy={busy} disabled={!online || active}>Connecter</Button></div></form>
    </dialog>}
  </section>
}

function Radar({ device, stale, refresh }) {
  const [posting, setPosting] = useState(false)
  const [submitted, setSubmitted] = useState(null)
  const reported = device.command
  const awaitingPoll = submitted && (!reported || (reported.id !== submitted.id && submitted.created_at > reported.created_at))
  const command = awaitingPoll ? submitted : reported
  useEffect(() => {
    if (submitted && !awaitingPoll) setSubmitted(null)
  }, [submitted, awaitingPoll])
  const locked = posting || ['pending', 'running'].includes(command?.status)
  const connected = remoteUp(device, stale)
  const ids = radarIds(device)
  const dual = ids.length === 2 && ids[1] === 2
  const feedbackAtBox = command?.kind === 'identify' ||
    (['read_radar', 'set_range', 'test_detection'].includes(command?.kind) && !command.radar_id)

  async function send(payload) {
    if (!connected || locked) return false
    setPosting(true)
    try {
      setSubmitted(await api.post(`${pathFor(device.device_id)}/commands`, payload))
      refresh()
      return true
    } catch (e) {
      toast(errorText(e), 'err')
      return false
    } finally { setPosting(false) }
  }

  return <section className="card installation-pad"><div className="installation-title"><h2>{ids.length > 1 ? 'Portée des radars' : 'Portée du radar'}</h2></div>
    <div className="radar-editors">{ids.map(id => {
      const label = dual ? (id === 1 ? 'Radar gauche · R1' : 'Radar droit · R2') : `Radar R${id}`
      const snapshot = device.radar_configs[id]
      return <RadarRange key={`${id}-${snapshot?.revision}-${snapshot?.gate_cm}`} id={id} label={label}
        snapshot={snapshot} online={connected && device.radar_ids.includes(id)} connected={connected} locked={locked}
        failed={device.radar_read_required.includes(id)} audio={device.audio_available} send={send}
        command={command?.radar_id === id ? command : null} />
    })}</div>
    {device.audio_available && <div className="actions"><Button disabled={!connected || locked} onClick={() => send({ kind: 'identify' })}>Faire sonner le boîtier</Button></div>}
    {feedbackAtBox && <CommandFeedback command={command} />}
  </section>
}

function RadarRange({ id, label, snapshot, online, connected, locked, failed, audio, send, command }) {
  const rangeId = useId()
  const [draft, setDraft] = useState(null)
  const [confirm, setConfirm] = useState(false)
  const config = snapshot?.config
  const split = config && config.moving_max_gate !== config.stationary_max_gate
  const gate = draft ?? (config ? Math.max(config.moving_max_gate, config.stationary_max_gate) : 2)
  const changed = config && (split || gate !== config.moving_max_gate)
  const canApply = online && !locked && !failed && !!snapshot?.gate_cm && changed
  const rangeText = snapshot?.gate_cm ? distance(gate, snapshot.gate_cm) : ''
  const radius = gate * 16
  async function apply() {
    if (!canApply) return
    setConfirm(false)
    await send({ kind: 'set_range', radar_id: id, moving_max_gate: gate, stationary_max_gate: gate,
      expected_revision: snapshot.revision, expected_gate_cm: snapshot.gate_cm })
  }
  return <section className="radar-editor" aria-label={label}><h3>{label}</h3>
    {snapshot?.gate_cm ? <><div className="installation-radar"><svg viewBox="34 22 232 142" role="img" aria-label="Secteur théorique de portée du radar">
      {[2, 4, 6, 8].map((g) => { const r = g * 16; return <path key={g} d={`M${150-r*.866} ${154-r*.5} A${r} ${r} 0 0 1 ${150+r*.866} ${154-r*.5}`} fill="none" stroke="#E4E8EE" /> })}
      <path d={`M150 154 L${150-radius*.866} ${154-radius*.5} A${radius} ${radius} 0 0 1 ${150+radius*.866} ${154-radius*.5} Z`} fill="#C2D5FA" fillOpacity=".6" stroke="#386FCD" strokeDasharray={changed ? '5 5' : undefined} />
      <circle cx="150" cy="154" r="8" fill="#09234A" /></svg>
      <div className="radar-grid"><label htmlFor={rangeId}>Portée<span className="sr-only"> · {label}</span></label>
        <input id={rangeId} type="range" min={2} max={8} step={1} value={gate} aria-valuetext={rangeText} disabled={!online || locked || failed} onChange={e => setDraft(Number(e.target.value))} />
        <output htmlFor={rangeId}>{rangeText}</output>
        <div className="radar-ticks" aria-hidden="true">{[2, 4, 6, 8].map(g => <span key={g} className={`t${g}`} style={{ '--p': (g - 2) / 6 }}>{distance(g, snapshot.gate_cm)}</span>)}</div></div></div>
      {split && <p className="note">Le boîtier utilise actuellement deux distances ({distance(config.moving_max_gate, snapshot.gate_cm)} et {distance(config.stationary_max_gate, snapshot.gate_cm)}). Appliquer la portée les remplacera toutes les deux.</p>}
      </> : online && <p className="note">{snapshot ? 'Résolution inconnue. Relisez les réglages.' : 'Lisez les réglages pour afficher la portée.'}</p>}
    {!online && connected && <p className="note">Radar indisponible.</p>}
    {failed && online && !locked && <p className="note">Relisez les réglages de ce radar pour modifier sa portée.</p>}
    <CommandFeedback command={command} />
    <div className="actions"><Button disabled={!online || locked} onClick={async () => { if (await send({ kind: 'read_radar', radar_id: id })) setDraft(null) }}>{snapshot ? 'Relire les réglages' : 'Lire les réglages'}</Button>
      <Button variant="p" disabled={!canApply} onClick={() => setConfirm(true)}>Appliquer la portée</Button>
      {audio && <Button title={draft !== null && changed ? 'Appliquez la portée avant de la tester.' : undefined} disabled={!online || locked || (draft !== null && changed)} onClick={() => send({ kind: 'test_detection', radar_id: id })}>Tester la détection (30 s)</Button>}</div>
    <ConfirmDialog open={confirm && !!canApply} title={`${label} · Appliquer ${rangeText} ?`} confirmLabel="Appliquer" onConfirm={apply} onCancel={() => setConfirm(false)}>
      Ce radar sera brièvement en maintenance.
    </ConfirmDialog>
  </section>
}

export function EnrollDevice() {
  const [id, setId] = useState(''), [organization, setOrganization] = useState(''), [result, setResult] = useState(null), [busy, setBusy] = useState(false)
  const [companies, setCompanies] = useState(null)
  // On failure companies stays null and the alias input below is the fallback.
  useEffect(() => { api.get('/platform/overview').then(o => setCompanies(o.companies)).catch(() => {}) }, [])
  async function enroll(e) { e.preventDefault(); setBusy(true); setResult(null)
    try { setResult(await api.post('/staff/device-installations', { device_id: id, organization })) }
    catch (err) { toast(errorText(err), 'err') } finally { setBusy(false) }
  }
  async function copy(text, done) {
    try { await navigator.clipboard.writeText(text); toast(done) } catch { toast('Copie impossible. Sélectionnez le texte à la main.', 'err') }
  }
  const link = result && `${location.origin}${result.installation_path}`
  const pick = e => { setOrganization(e.target.value); setResult(null) }
  return <><PageHeader title="Préparer un boîtier NFC" /><form className="card installation-pad installation-stack" onSubmit={enroll}><p>Prépare le boîtier pour une entreprise et génère le jeton à flasher dans son firmware. Une nouvelle préparation annule l’ancien jeton et les commandes en cours.</p>
    <label className="field">Identifiant du boîtier<input className="input" pattern="esp32-[0-9A-F]{12}" required value={id} onChange={e => { setId(e.target.value); setResult(null) }} placeholder="esp32-0123456789AB" /></label>
    {companies?.length ? <label className="field">Entreprise<select className="input" required value={organization} onChange={pick}>
      <option value="">Choisir une entreprise</option>{companies.map(c => <option key={c.organization} value={c.organization}>{c.name} ({c.organization})</option>)}</select></label>
      : <label className="field">Alias Keycloak de l’entreprise<input className="input" pattern="[a-zA-Z0-9_-]+" maxLength={100} required value={organization} onChange={pick} placeholder="demo-a" /></label>}
    <Button variant="p" type="submit" busy={busy}>Préparer et générer un jeton</Button>
    {result && <><section className="installation-stack enroll-block"><h2>Pour le firmware · équipe OptiSpace uniquement</h2>
      <p>À flasher dans CONTROL_TOKEN. Ne le transmettez pas à l’entreprise. Affiché une seule fois.</p>
      <div className="enroll-copy"><input className="input" type="password" readOnly aria-label="Jeton de contrôle" value={result.control_token} autoComplete="off" onFocus={e => e.target.select()} />
        <Button onClick={() => copy(result.control_token, 'Jeton copié.')}>Copier</Button></div>
      <div className="actions"><Button onClick={() => setResult(null)}>Masquer et oublier le jeton</Button></div></section>
      <section className="installation-stack enroll-block enroll-rule"><h2>Pour l’étiquette NFC</h2>
        <p>Lien à écrire dans le tag, sans secret.</p>
        <div className="enroll-copy"><code>{link}</code><Button onClick={() => copy(link, 'Lien copié.')}>Copier</Button></div></section></>}
  </form></>
}
