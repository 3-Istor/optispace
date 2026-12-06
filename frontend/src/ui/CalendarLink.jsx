import { useEffect, useId, useRef, useState } from 'react'
import { api } from '../api.js'
import { errorText } from '../messages.js'
import { Button } from './Button.jsx'
import { ConfirmDialog } from './ConfirmDialog.jsx'
import { toast } from './Toast.jsx'

const PROVIDERS = [
  ['outlook', 'Outlook', 'Microsoft 365, Outlook.com'],
  ['google', 'Google Agenda', 'Gmail, Workspace'],
  ['apple', 'Apple', 'iCloud, iPhone, Mac'],
  ['other', 'Autre', 'Proton, Thunderbird…'],
]
const NAMES = { outlook: 'Outlook', google: 'Google Agenda', apple: 'Apple', other: 'Autre agenda' }
const K = ({ children }) => <span className="kbd">{children}</span>

// Provider-specific instructions: where to copy the private link (step 1) and where to paste ours (step 2).
const GET = {
  outlook: <ol className="how">
    <li>Ouvrez <b>Outlook sur le web</b>, puis le <b>Calendrier</b>.</li>
    <li><K>⚙ Paramètres</K> › <b>Calendrier</b> › <b>Calendriers partagés</b>.</li>
    <li>Sous <b>Publier un calendrier</b> : choisissez votre calendrier et l’autorisation <b>Peut afficher quand je suis occupé(e)</b>, puis <b>Publier</b>. Le lien ne montre alors que vos heures occupées.</li>
    <li>Copiez le lien <b>ICS</b>.</li>
  </ol>,
  google: <><ol className="how">
    <li>Ouvrez <b>Google Agenda</b> sur ordinateur.</li>
    <li><K>⚙ Paramètres</K> › à gauche, sous <b>Paramètres de mes agendas</b>, cliquez sur votre agenda.</li>
    <li>Section <b>Intégrer l’agenda</b> : copiez l’<b>Adresse secrète au format iCal</b>. Elle donne accès à tout votre agenda : OptiSpace la garde chiffrée et n’en lit que vos heures occupées. Pour couper l’accès : <b>Réinitialiser</b> l’adresse secrète dans Google Agenda.</li>
  </ol><p className="cal-warn">Ne prenez pas l’« adresse publique » : elle ne marche que si l’agenda est public.</p></>,
  apple: <><ol className="how">
    <li>Sur <b>iCloud.com</b> ou dans <b>Calendrier</b> sur Mac, ouvrez le partage de votre calendrier (icône à côté de son nom).</li>
    <li>Cochez <b>Calendrier public</b>.</li>
    <li>Copiez le lien (il commence par <code>webcal://</code>).</li>
  </ol><p className="cal-warn">Chez Apple, ce lien montre aussi les titres à qui le possède. OptiSpace n’en lit que les heures.</p></>,
  other: <ol className="how">
    <li>Dans les réglages de votre agenda, cherchez <b>Partager</b>, <b>Publier</b> ou <b>Exporter par lien</b>.</li>
    <li>Copiez le lien <b>iCal</b> ou <b>ICS</b> (il commence souvent par <code>https://</code> ou <code>webcal://</code>).</li>
  </ol>,
}
const SKIP = {
  outlook: ['Je ne trouve pas « Publier un calendrier »', 'Votre organisation l’a sans doute désactivé. Passez cette étape : vos réservations pourront quand même apparaître dans Outlook.'],
  google: ['Je ne vois pas l’« adresse secrète »', 'Sur un compte d’entreprise ou d’école, l’administrateur peut la masquer. Passez cette étape : vos réservations pourront quand même apparaître dans Google Agenda.'],
}
const SUBSCRIBE = {
  outlook: <ol className="how">
    <li>Dans le <b>Calendrier</b> d’Outlook sur le web : <b>Ajouter un calendrier</b> › <b>S’abonner à partir du web</b>.</li>
    <li>Collez le lien, nommez-le <b>OptiSpace</b>, puis <b>Importer</b>.</li>
  </ol>,
  google: <ol className="how">
    <li>Dans Google Agenda sur ordinateur, à gauche : <b>Autres agendas</b> › <K>+</K> › <b>À partir de l’URL</b>.</li>
    <li>Collez le lien, puis <b>Ajouter l’agenda</b>. Il apparaît aussi sur votre téléphone.</li>
  </ol>,
  apple: <ol className="how">
    <li>Sur Mac ou iPhone, le bouton <b>Ouvrir dans Calendrier</b> ci-dessus propose l’abonnement directement.</li>
    <li>Sinon, sur Mac : <b>Fichier</b> › <b>Nouvel abonnement à un calendrier</b>, et collez le lien.</li>
  </ol>,
  other: <ol className="how">
    <li>Cherchez <b>S’abonner</b>, <b>Ajouter depuis Internet</b> ou <b>Ajouter par URL</b>.</li>
    <li>Collez le lien et nommez l’agenda <b>OptiSpace</b>.</li>
  </ol>,
}

function Wizard({ me, onClose, refresh }) {
  const ref = useRef(null)
  const id = useId()
  const [s, setS] = useState(0)
  const [provider, setProvider] = useState(me.calendar.source_provider ?? 'outlook')
  const [want, setWant] = useState({ in: !me.calendar.source_linked, out: !me.calendar.feed_linked })
  const [url, setUrl] = useState('')
  const [check, setCheck] = useState(null) // { n } after a successful PUT, { err } otherwise
  const [skipped, setSkipped] = useState(false) // provider's "can't find it" details opened: the step may be passed
  const [busy, setBusy] = useState(false)
  const [token, setToken] = useState(null)
  const [copied, setCopied] = useState(false)
  const body = useRef(null)
  const alive = useRef(true) // a response landing after the dialog closed only refreshes `me`
  useEffect(() => { ref.current.showModal(); return () => { alive.current = false } }, [])
  useEffect(() => {
    const h = body.current.querySelector('.cal-q')
    h.tabIndex = -1
    h.focus()
  }, [s])
  useEffect(() => {
    if (!copied) return
    const t = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(t)
  }, [copied])

  const path = [0, ...(want.in ? [1] : []), ...(want.out ? [2] : []), 3]
  const i = path.indexOf(s)
  const feedUrl = token && `${location.origin}/api/v1/calendar.ics?token=${encodeURIComponent(token)}`
  const appleUrl = token && `webcal://${location.host}/api/v1/calendar.ics?token=${encodeURIComponent(token)}`
  const canNext = s === 0 ? want.in || want.out : s === 1 ? check?.n !== undefined || (skipped && want.out) : s === 2 ? !!token : true

  async function verify() {
    setBusy(true)
    let r
    try {
      r = { n: (await api.put('/me/calendar/source', { url: url.trim(), provider })).busy_next_7_days }
    } catch (e) {
      r = { err: errorText(e) }
    }
    if (!alive.current) return refresh()
    setCheck(r)
    setBusy(false)
  }
  async function createFeed() {
    setBusy(true)
    let t = null
    try { t = (await api.post('/me/calendar/feed')).token } catch (e) { if (alive.current) toast(errorText(e), 'err') }
    if (!alive.current) return refresh()
    setToken(t)
    setBusy(false)
  }
  async function copy() {
    try { await navigator.clipboard.writeText(feedUrl); setCopied(true) } catch { toast('Copie impossible : sélectionnez le lien à la main.', 'err') }
  }
  const pickProvider = (p) => { setProvider(p); setCheck(null); setSkipped(false); setToken(null); setCopied(false) }
  const next = () => (s === 3 ? ref.current.close() : setS(path[i + 1]))

  const skip = SKIP[provider]
  return (
    <dialog ref={ref} className="modal cal" aria-labelledby={id} onClose={(e) => { e.stopPropagation(); onClose() }}>
      <div className="cal-h">
        <h2 id={id}>Lier mon agenda</h2>
        <div className="cal-steps" aria-hidden="true">
          {[0, 1, 2, 3].map((k) => <i key={k} className={k <= Math.round(i / (path.length - 1) * 3) ? 'on' : ''} />)}
        </div>
      </div>
      <div className="cal-b" key={s} ref={body}>
        <span className="sr-only" role="status">Étape {i + 1} sur {path.length}</span>
        {s === 0 && <>
          <p className="cal-q">Quel agenda utilisez-vous ?</p>
          <div className="cal-prov" role="radiogroup" aria-label="Fournisseur">
            {PROVIDERS.map(([v, name, sub]) => (
              <label key={v}><input type="radio" name="provider" checked={provider === v} onChange={() => pickProvider(v)} />{name}<small>{sub}</small></label>
            ))}
          </div>
          <p className="cal-q" style={{ marginBottom: 0 }}>Que voulez-vous relier ?</p>
          <label className="cal-opt"><input type="checkbox" checked={want.in} onChange={(e) => setWant({ ...want, in: e.target.checked })} />
            <span><b>Mon agenda dans OptiSpace</b><small>En réservant, vous voyez quand vous êtes déjà occupé. Seuls les débuts et fins sont lus, pas les titres.</small></span></label>
          <label className="cal-opt"><input type="checkbox" checked={want.out} onChange={(e) => setWant({ ...want, out: e.target.checked })} />
            <span><b>Mes réservations OptiSpace dans mon agenda</b><small>Chaque réservation apparaît dans un agenda « OptiSpace » à côté des vôtres.</small></span></label>
        </>}
        {s === 1 && <>
          <p className="cal-q">1. Récupérez le lien privé de votre agenda</p>
          {GET[provider]}
          <p className="cal-q" style={{ marginTop: 6 }}>2. Collez-le ici</p>
          <form className="cal-copy" onSubmit={(e) => { e.preventDefault(); verify() }}>
            <input className="input" aria-label="Lien de l’agenda" placeholder="https://… ou webcal://…" value={url} onChange={(e) => { setUrl(e.target.value); setCheck(null) }} />
            <Button type="submit" busy={busy} disabled={!url.trim()}>Vérifier</Button>
          </form>
          <div role="status">
            {check?.n !== undefined && <p className="cal-ok">✓ Agenda lu : {check.n} créneaux occupés dans les 7 prochains jours.</p>}
            {check?.err && <p className="cal-bad">{check.err}</p>}
          </div>
          {skip && <details className="cal-skip" onToggle={(e) => e.currentTarget.open && setSkipped(true)}><summary>{skip[0]}</summary><p className="muted">{skip[1]}</p></details>}
        </>}
        {s === 2 && <>
          <p className="cal-q">1. Créez votre lien d’abonnement</p>
          <p className="muted" style={{ fontSize: 13.5 }}>Ce lien est personnel : ne le partagez pas. Vous pourrez le remplacer depuis le Profil.</p>
          {me.calendar.feed_linked && !token && <p className="cal-warn">Votre lien actuel cessera de fonctionner : il faudra remplacer l’abonnement dans votre agenda.</p>}
          <div className="cal-copy">
            {token ? <>
              <input className="input" readOnly aria-label="Lien d’abonnement" value={feedUrl} onFocus={(e) => e.target.select()} />
              <Button onClick={copy}>{copied ? 'Copié' : 'Copier'}</Button>
              <span className="sr-only" role="status">{copied && 'Copié'}</span>
              {provider === 'apple' && <a className="btn btn-p" href={appleUrl}>Ouvrir dans Calendrier</a>}
            </> : <Button variant="p" busy={busy} onClick={createFeed}>{me.calendar.feed_linked ? 'Remplacer mon lien' : 'Créer mon lien'}</Button>}
          </div>
          <p className="cal-q">2. Abonnez-vous</p>
          {SUBSCRIBE[provider]}
          <p className="muted" style={{ fontSize: 13 }}>C’est votre agenda qui vient chercher le lien, à son rythme : de quelques heures (Outlook, Apple) à environ une journée (Google). Une réservation faite à l’instant peut mettre un moment à apparaître.</p>
        </>}
        {s === 3 && <>
          <p className="cal-q">C’est relié</p>
          <ul className="cal-done">
            {want.in && check?.n !== undefined && <li>Votre agenda s’affiche en hachures dans la vue semaine et sur la frise des salles.</li>}
            {want.out && token && <li>Vos réservations arrivent dans l’agenda « OptiSpace ».</li>}
          </ul>
          <p className="muted" style={{ fontSize: 13, marginTop: 10 }}>Pour changer ou couper un lien : Profil › Agenda.</p>
        </>}
      </div>
      <div className="cal-f">
        <Button disabled={s === 0 || busy} onClick={() => setS(path[i - 1])}>Retour</Button>
        <Button disabled={busy} onClick={() => ref.current.close()}>Annuler</Button>
        <Button variant="p" disabled={!canNext || busy} onClick={next}>{s === 3 ? 'Terminer' : 'Suivant'}</Button>
      </div>
    </dialog>
  )
}

// "Agenda" card of the Profile: link state of both .ics directions and the wizard that edits them.
export function CalendarCard({ me, setMe }) {
  const cal = me.calendar
  const [open, setOpen] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  if (!cal) return null
  const linked = cal.source_linked || cal.feed_linked

  const refresh = () => api.get('/me').then(setMe, () => {})
  async function unlink() {
    setBusy(true)
    try {
      if (cal.source_linked) await api.del('/me/calendar/source')
      if (cal.feed_linked) await api.del('/me/calendar/feed')
    } catch (e) {
      toast(errorText(e), 'err')
    }
    await refresh()
    setBusy(false)
    setConfirm(false)
  }
  const state = (on) => <span className={`cal-st${on ? ' on' : ''}`}>{on ? 'Lié' : 'Non lié'}</span>

  return (
    <section className="card side-card" aria-labelledby="cal-h">
      <h2 id="cal-h">Agenda</h2>
      <p className="muted" style={{ fontSize: 13, margin: '0 0 4px' }}>Voyez vos réservations dans votre agenda, et votre agenda en réservant.</p>
      <div className="line">
        <span className="cal-t"><b>Mes réservations dans mon agenda</b><small className="muted">Agenda « OptiSpace » à côté des vôtres</small></span>
        {state(cal.feed_linked)}
      </div>
      <div className="line">
        <span className="cal-t"><b>Mon agenda dans OptiSpace</b>
          <small className="muted">{cal.source_linked ? `${NAMES[cal.source_provider] ?? 'Agenda'} · créneaux occupés seulement` : 'Créneaux occupés seulement'}</small></span>
        {state(cal.source_linked)}
      </div>
      <div className="line cal-acts">
        <Button variant="p" onClick={() => setOpen(true)}>{linked ? 'Modifier' : 'Lier mon agenda'}</Button>
        {linked && <Button variant="g" onClick={() => setConfirm(true)}>Délier</Button>}
      </div>
      {open && <Wizard me={me} refresh={refresh} onClose={() => { setOpen(false); refresh() }} />}
      <ConfirmDialog open={confirm} title="Délier mon agenda ?" confirmLabel="Délier" danger busy={busy} onConfirm={unlink} onCancel={() => setConfirm(false)}>
        {[cal.source_linked && 'Le lien de votre agenda est effacé.', cal.feed_linked && 'Votre lien d’abonnement cesse de fonctionner.'].filter(Boolean).join(' ')}
      </ConfirmDialog>
    </section>
  )
}
