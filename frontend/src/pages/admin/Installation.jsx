import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { errorText } from '../../messages.js'
import { Link, useRoute } from '../../router.jsx'
import { usePolling } from '../../usePolling.js'
import { Button } from '../../ui/Button.jsx'
import { ConfirmDialog } from '../../ui/ConfirmDialog.jsx'
import { EmptyState } from '../../ui/EmptyState.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { PageHeader } from '../../ui/Shell.jsx'
import { toast } from '../../ui/Toast.jsx'
import { SpaceForm } from './Spaces.jsx'
import './installation.css'

const pathFor = id => `/installations/${encodeURIComponent(id)}`
const distance = (gate, cm) => `${(gate * cm / 100).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} m`
const EQUIPMENT = ['Écran', 'Visioconférence', 'Tableau blanc', 'Accessible PMR', 'Paperboard', 'Vidéoprojecteur']
const COMMAND_STATUS = { pending: 'Commande en attente du boîtier', running: 'Commande reçue : confirmation matérielle en attente',
  succeeded: 'Commande confirmée par le boîtier', expired: 'Délai dépassé : résultat non confirmé. Relisez les réglages.',
  failed: 'Commande échouée. Relisez les réglages avant de réessayer.' }

export function Installation() {
  const { query } = useRoute()
  const id = query.get('device')
  const load = useCallback(async () => {
    const [installations, spaces, settings] = await Promise.all([
      id ? api.get(pathFor(id)).then(d => [d]) : api.get('/installations'), api.get('/spaces'), api.get('/settings'),
    ])
    return { installations, spaces, settings, deviceId: id }
  }, [id])
  const { data, error, refresh } = usePolling(load, 3000)
  const header = <PageHeader title="Installer une salle"><Link to="/admin/spaces" className="btn btn-s">Salles et bulles</Link></PageHeader>
  if (!data || data.deviceId !== id) return <>{header}{error ? <EmptyState title="Installation indisponible">{errorText(error)}</EmptyState> : <Loader label="Recherche du boîtier" />}</>
  if (!id) return <>{header}<p className="muted">Scannez l’étiquette NFC du boîtier ou choisissez un objet préparé pour votre entreprise.</p>
    <div className="card rows">{data.installations.map(d => <Link className="hl" key={d.device_id} to={`/admin/install?device=${encodeURIComponent(d.device_id)}`}>
      <b>{d.device_id}</b><span>{d.online ? 'Connecté' : 'À connecter'} · {d.space_id ? 'Salle associée' : 'Nouvelle installation'}</span>
    </Link>)}{!data.installations.length && <p className="installation-pad muted">Aucun boîtier préparé. L’équipe OptiSpace doit d’abord l’enregistrer pour votre entreprise.</p>}</div></>
  const device = data.installations[0]
  const space = data.spaces.find(s => s.id === device.space_id)
  return <>{header}{error && <p role="alert" className="note">Actualisation interrompue : les dernières données affichées peuvent être périmées.</p>}
    <div className="installation-layout"><div className="installation-stack">
      <SpaceForm key={space?.id ?? device.device_id} embedded space={space ?? { type: 'meeting_room' }} settings={data.settings}
        known={[...new Set([...EQUIPMENT, ...data.spaces.flatMap(s => s.equipment)])]}
        saveRequest={space ? undefined : body => api.post(`${pathFor(id)}/space`, body)} onSaved={refresh} />
      <Connection device={device} stale={!!error} refresh={refresh} />
      <Radar device={device} stale={!!error} refresh={refresh} />
    </div><aside className="card installation-summary"><h2>Le boîtier de cette salle</h2><img src="/optispace.svg" alt="OptiSpace" width="64" height="64" />
      <b>{device.device_id}</b><p className="muted">{device.online && !error ? 'Connecté au serveur' : 'Hors ligne ou premier Wi-Fi'}</p>
      {!device.control_ready && <p className="note">L’équipe OptiSpace doit activer le contrôle de ce boîtier.</p>}
      <dl><dt>Salle</dt><dd>{space?.name ?? 'À créer'}</dd><dt>Radars UART</dt><dd>{device.radar_ids.length || 'Aucun déclaré'}</dd><dt>Mise en service</dt><dd>{device.seal === 'sealed' ? 'Scellé' : 'Actif'}</dd></dl>
      <Button onClick={async () => { try { await navigator.clipboard.writeText(location.href); toast('Lien NFC copié.') } catch { toast('Copiez l’adresse depuis votre navigateur.', 'err') } }}>Copier le lien NFC</Button>
      <p className="muted">Le lien ouvre cette page après connexion à votre compte. Il ne contient aucun secret.</p>
      {space && <Link to={`/admin/devices?id=${encodeURIComponent(id)}`} className="btn btn-s">Vérifier et desceller le boîtier</Link>}
    </aside></div></>
}

function CommandFeedback({ command }) {
  if (!command) return null
  return <p className="note" role="status">{COMMAND_STATUS[command.status] ?? command.status}{command.error_code && ` (${command.error_code})`}</p>
}

function Connection({ device, stale, refresh }) {
  const [open, setOpen] = useState(false)
  const [ssid, setSsid] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const dialog = useRef(null)
  const active = ['pending', 'running'].includes(device.command?.status)
  const online = device.online && !stale
  useEffect(() => { if (open) dialog.current.showModal() }, [open])
  async function submit(e) {
    e.preventDefault(); setBusy(true)
    try { await api.post(`${pathFor(device.device_id)}/commands`, { kind: 'set_wifi', ssid, password }); setOpen(false); setPassword(''); refresh() }
    catch (err) { toast(errorText(err), 'err'); setPassword('') }
    finally { setBusy(false) }
  }
  return <section className="card installation-pad"><h2>La connexion du boîtier</h2>
    {online ? <><p><b>{device.wifi_ssid || 'Réseau Wi-Fi'}</b>{device.wifi_rssi != null && ` · ${device.wifi_rssi} dBm`}</p>
      <p className="muted">Connexion au serveur vérifiée. Le nouveau Wi-Fi ne sera confirmé qu’après reconnexion.</p>
      <Button disabled={!device.control_ready || !device.wifi_change_available || active} onClick={() => { setSsid(device.wifi_ssid ?? ''); setOpen(true) }}>Modifier le Wi-Fi</Button>
      {!device.wifi_change_available && <p className="muted">Le changement distant de Wi-Fi doit être activé sur le serveur.</p>}</>
      : <><p>Pour le premier Wi-Fi ou une perte de réseau, configurez l’objet à proximité.</p><ol className="installation-instructions">
        <li>Maintenez BOOT pendant 3 secondes. L’objet ouvre la configuration pendant 5 minutes.</li>
        <li>Rejoignez le réseau <b>OptiSpace-{device.device_id.slice(-6)}</b> avec le code Wi-Fi indiqué sur son étiquette d’installation.</li>
        <li>Ouvrez <a href="http://192.168.4.1" target="_blank" rel="noopener noreferrer">la page locale du boîtier</a> et renseignez le réseau 2,4 GHz de l’entreprise.</li>
        <li>Revenez sur votre réseau habituel, puis sur cette page. La confirmation apparaît quand le boîtier contacte le serveur.</li></ol><Button onClick={refresh}>Vérifier la connexion</Button></>}
    <p className="muted">Réseau 2,4 GHz avec mot de passe WPA2. Les réseaux avec portail captif ou identifiant individuel ne sont pas pris en charge.</p>
    {device.command?.kind === 'set_wifi' && <CommandFeedback command={device.command} />}
    {open && <dialog ref={dialog} className="modal" aria-labelledby="wifi-title" onClose={() => { setOpen(false); setPassword('') }}>
      <form className="installation-stack" onSubmit={submit}><h2 id="wifi-title">Changer de réseau Wi-Fi</h2><label className="field">Nom du réseau<input className="input" value={ssid} required maxLength={32} onChange={e => setSsid(e.target.value)} autoComplete="off" /></label>
        <label className="field">Mot de passe<input className="input" type="password" value={password} required minLength={8} maxLength={63} onChange={e => setPassword(e.target.value)} autoComplete="new-password" /></label>
        <p className="muted">Le boîtier tentera le nouveau réseau puis reviendra au précédent si la connexion au serveur échoue.</p><div className="actions"><Button onClick={() => dialog.current.close()}>Annuler</Button><Button type="submit" variant="p" busy={busy}>Envoyer au boîtier</Button></div></form>
    </dialog>}
  </section>
}

function Radar({ device, stale, refresh }) {
  const [id, setId] = useState(1)
  const snapshot = device.radar_configs[String(id)]
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const active = ['pending', 'running'].includes(device.command?.status)
  const online = device.online && !stale && device.control_ready && device.radar_ids.includes(id)
  const failed = device.radar_read_required.includes(id)
  useEffect(() => setDraft(null), [id, snapshot?.revision, snapshot?.gate_cm])
  const gates = draft ?? (snapshot ? [snapshot.config.moving_max_gate, snapshot.config.stationary_max_gate] : [2, 2])
  const changed = snapshot && (gates[0] !== snapshot.config.moving_max_gate || gates[1] !== snapshot.config.stationary_max_gate)
  async function send(kind) {
    setBusy(true)
    try { await api.post(`${pathFor(device.device_id)}/commands`, { kind, radar_id: id, ...(kind === 'set_range' ? {
      moving_max_gate: gates[0], stationary_max_gate: gates[1], expected_revision: snapshot.revision, expected_gate_cm: snapshot.gate_cm,
    } : {}) }); setDraft(null); setConfirm(false); refresh() }
    catch (e) { toast(errorText(e), 'err') }
    finally { setBusy(false) }
  }
  return <section className="card installation-pad"><div className="installation-title"><h2>La portée du radar</h2><select className="input" aria-label="Radar à configurer" value={id} onChange={e => setId(Number(e.target.value))}>
    {[...new Set([id, ...device.radar_ids])].sort().map(i => <option key={i} value={i}>Radar R{i}</option>)}</select></div>
    <p className="muted">Le boîtier exécute la commande, attend les acquittements puis relit le radar. Aucun succès n’est annoncé avant cette vérification.</p>
    {snapshot?.gate_cm ? <><div className="installation-radar"><svg viewBox="0 0 300 180" role="img" aria-label="Secteur théorique de portée du radar">
      {[1, 0].map((n) => { const r = gates[n] * 16; return <path key={n} d={`M150 154 L${150-r*.866} ${154-r*.5} A${r} ${r} 0 0 1 ${150+r*.866} ${154-r*.5} Z`} fill={n ? '#C1E9E9' : '#C2D5FA'} fillOpacity=".6" stroke={n ? '#359B9D' : '#386FCD'} strokeDasharray={changed ? '5 5' : undefined} /> })}<circle cx="150" cy="154" r="8" fill="#09234A" /></svg>
      <div className="installation-stack">{['Présence en mouvement', 'Présence immobile'].map((label, n) => <label className="field" key={label}>{label}<b>{distance(gates[n], snapshot.gate_cm)}</b><input type="range" min={2} max={8} step={1} value={gates[n]} disabled={!online || busy || active || failed} onChange={e => setDraft(gates.map((v, i) => i === n ? Number(e.target.value) : v))} /></label>)}</div></div>
      <p className="muted">Résolution lue : {snapshot.gate_cm} cm. Sensibilités et délai conservés. Cet aperçu ne certifie pas la couverture de la salle.</p></>
      : <p className="note">{snapshot ? 'Résolution inconnue : application en mètres indisponible.' : 'Relisez les réglages avant de modifier la portée.'}</p>}
    {!online && <p className="note">Le boîtier doit être connecté et déclarer un radar UART disponible.</p>}
    {device.command?.kind !== 'set_wifi' && <CommandFeedback command={device.command} />}
    <div className="actions"><Button disabled={!online || busy || active} busy={busy} onClick={() => send('read_radar')}>Relire les réglages</Button>
      <Button variant="p" disabled={!online || busy || active || failed || !changed || !snapshot?.gate_cm} onClick={() => setConfirm(true)}>Appliquer au boîtier</Button></div>
    <ConfirmDialog open={confirm} title="Appliquer les nouvelles portées ?" confirmLabel="Appliquer" busy={busy} onConfirm={() => send('set_range')} onCancel={() => setConfirm(false)}>
      Le radar sera brièvement en maintenance pendant le réglage. Les réservations restent gérées par le serveur.
    </ConfirmDialog>
  </section>
}

export function EnrollDevice() {
  const [id, setId] = useState(''), [organization, setOrganization] = useState(''), [result, setResult] = useState(null), [busy, setBusy] = useState(false)
  async function enroll(e) { e.preventDefault(); setBusy(true); setResult(null)
    try { setResult(await api.post('/staff/device-installations', { device_id: id, organization })) }
    catch (err) { toast(errorText(err), 'err') } finally { setBusy(false) }
  }
  return <><PageHeader title="Préparer un boîtier NFC" /><form className="card installation-pad installation-stack" onSubmit={enroll}><p>Réservez le boîtier à une entreprise avant installation. Cette opération renouvelle son jeton de contrôle et annule les commandes en cours.</p>
    <label className="field">Identifiant du boîtier<input className="input" pattern="esp32-[0-9A-F]{12}" required value={id} onChange={e => { setId(e.target.value); setResult(null) }} placeholder="esp32-0123456789AB" /></label>
    <label className="field">Alias Keycloak de l’entreprise<input className="input" pattern="[a-zA-Z0-9_-]+" maxLength={100} required value={organization} onChange={e => { setOrganization(e.target.value); setResult(null) }} placeholder="demo-a" /></label>
    <Button variant="p" type="submit" busy={busy}>Préparer et générer un jeton</Button>
    {result && <div className="installation-stack"><p>À provisionner dans CONTROL_TOKEN par canal privé. Ce jeton n’est affiché qu’une fois et ne doit pas figurer dans l’étiquette NFC.</p><label className="field">Jeton de contrôle<input className="input" type="password" readOnly value={result.control_token} autoComplete="off" onFocus={e => e.target.select()} /></label>
      <Button onClick={() => setResult(null)}>Masquer et oublier le jeton</Button><p>Lien à écrire dans l’étiquette : <code>{location.origin}{result.installation_path}</code></p></div>}
  </form></>
}
