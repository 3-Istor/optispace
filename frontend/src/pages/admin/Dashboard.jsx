import { Fragment, useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { assistantErrorText, DEVICE_STATES, deviceState, errorText, floorLabel, SPACE_STATES, SPACE_TYPES } from '../../messages.js'
import { Link } from '../../router.jsx'
import { dayLabel, fmtAgo, fmtDayMonth, fmtDelta, fmtDuration, fmtPeriod, fmtTime, fromParis, toParis } from '../../time.js'
import { usePolling } from '../../usePolling.js'
import { Button } from '../../ui/Button.jsx'
import { EmptyState } from '../../ui/EmptyState.jsx'
import { Icon } from '../../ui/Icon.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { Count, LiveDot } from '../../ui/motion.jsx'
import { RequestWait } from '../../ui/RequestWait.jsx'
import { PageHeader } from '../../ui/Shell.jsx'

// [label, Paris days ending today, synthesis title]
const PERIODS = {
  today: ['Aujourd’hui', 1, 'Synthèse d’aujourd’hui'],
  '7d': ['7 derniers jours', 7, 'Synthèse des 7 derniers jours'],
  '30d': ['30 derniers jours', 30, 'Synthèse des 30 derniers jours'],
}
// The four durations of the opening hours: [kpis key, label, bar colour, a rise is good news].
const DURATIONS = [
  ['occupied_reserved_min', 'Occupé avec réservation', '#1E56D6', true],
  ['occupied_unreserved_min', 'Occupé sans réservation', '#8FB0F0', false],
  ['reserved_empty_min', 'Réservé sans personne', '#E8A3A3', false],
  ['released_min', 'Libéré pour les autres', '#7CCB9C', true],
]
const UNMEASURED = 'repeating-linear-gradient(135deg, #A7B0BD 0 2px, transparent 2px 5px)'
const SHORT_TYPES = { meeting_room: 'Salle', individual_booth: 'Bulle' }
const DAYS = ['lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.', 'dim.']
const TODO = ['new', 'offline', 'sealed']
const GREY = '#8A94A3'
const byName = (a, b) => a.name.localeCompare(b.name, 'fr')

const loadLive = async () => {
  const [spaces, devices] = await Promise.all([api.get('/spaces'), api.get('/devices')])
  return { spaces: spaces.sort(byName), devices }
}

// One decimal, half up (exigences §6.1): 56.25 -> "56,3".
const nf = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })
const pct = (v) => `${nf.format(v)} %`
const dur = (v) => fmtDuration(Math.round(v))
const pts = (v) => `${v} pt${v > 1 ? 's' : ''}`
const ofReserved = (k, key) => (k.reserved_initial_min ? `${pct(100 * k[key] / k.reserved_initial_min)} du temps réservé` : 'aucune réservation')

// From Paris midnight `days - 1` days ago to the next Paris midnight; the backend cuts the period at now.
function bounds(days) {
  const day = (n) => new Date(Date.parse(`${toParis(new Date()).date}T12:00Z`) + n * 864e5).toISOString().slice(0, 10)
  return new URLSearchParams({ from: fromParis(day(1 - days), '00:00').toISOString(), to: fromParis(day(1), '00:00').toISOString() })
}

// "lun.–ven., 9 h–18 h"; days that do not follow each other are listed.
function openHours({ open_days, open_hour, close_hour }) {
  const d = [...open_days].map(Number).sort()
  const days = d.length > 2 && d.at(-1) - d[0] === d.length - 1 ? `${DAYS[d[0] - 1]}–${DAYS[d.at(-1) - 1]}` : d.map((i) => DAYS[i - 1]).join(', ')
  return `${days}, ${open_hour} h–${close_hour} h`
}

// Gap to the previous period, green when it moves the good way.
function Delta({ d, good, fmt }) {
  const text = fmtDelta(d, fmt)
  return text && <span className={`tag ${(d > 0) === good ? 'good' : 'bad'}`} title="Par rapport à la période précédente">{text}</span>
}

// Share of reserved time that was occupied: green from 60 %, orange from 45 %, red below; uncoloured on weak measures.
function Share({ v, reliable }) {
  if (v == null) return <span className="muted">—<span className="sr-only"> aucune réservation</span></span>
  const tone = !reliable ? '' : v >= 60 ? 'good' : v >= 45 ? 'warn' : 'bad'
  return <span className={`tag ${tone}`} title={reliable ? undefined : 'Mesures insuffisantes pour conclure'}>{pct(v)}<span className="sr-only"> du temps réservé occupé</span></span>
}

const Swatch = ({ color, children }) => (
  <span className="st" style={{ fontSize: 12, color: '#5B6676', whiteSpace: 'normal' }}><span style={{ width: 10, height: 10, borderRadius: 2, background: color, flex: 'none' }} />{children}</span>
)

// The four durations and the unmeasured minutes as shares of the space's opening hours; the rest is free time.
function Bar({ k }) {
  const parts = [...DURATIONS, ['unknown_min', 'Non mesuré', UNMEASURED]].filter(([key]) => key !== 'unknown_min' || k[key])
  const label = parts.map(([key, name]) => `${name.toLowerCase()} ${fmtDuration(k[key])}`).join(', ')
  return (
    <span className="bar wide-only" role="img" aria-label={`Sur ${fmtDuration(k.period_min)} ouvrées : ${label}.`}>
      {parts.map(([key, , color]) => <i key={key} style={{ width: `${k.period_min ? (100 * k[key]) / k.period_min : 0}%`, background: color }} />)}
    </span>
  )
}

// Bars per Paris hour of day: `hourly` items of several days add up. Opening hours, widened to the hours
// that hold data. Full height is one hour, or the largest bar when days add up beyond it.
function HourChart({ hourly, days, low, open }) {
  const by = {}
  for (const h of hourly) {
    const sum = (by[Number(toParis(new Date(h.start_at)).time.slice(0, 2))] ??= [0, 0])
    sum[0] += h.reserved_min
    sum[1] += h.used_min
  }
  const filled = Object.keys(by).map(Number).filter((h) => by[h][0] || by[h][1])
  const lo = Math.min(open?.open_hour ?? 8, ...filled)
  const hours = Array.from({ length: Math.max((open?.close_hour ?? 19) - 1, ...filled) - lo + 1 }, (_, i) => lo + i)
  const top = Math.max(60, ...filled.flatMap((h) => by[h]))
  const every = Math.ceil(hours.length / 6) // at most six hour labels, so they fit a phone
  const total = (i) => fmtDuration(filled.reduce((n, h) => n + by[h][i], 0))
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <span style={{ display: 'flex', gap: 14 }}><Swatch color="#C9D6F5">Réservé</Swatch><Swatch color="#1E56D6">Utilisé</Swatch></span>
      <div className="chart" role="img" aria-label={`Par heure, de ${lo} h à ${hours.at(-1) + 1} h : ${total(0)} réservées, ${total(1)} utilisées.`}>
        <span className="chart-top num">{fmtDuration(top)}</span>
        {hours.map((h, i) => {
          const [reserved, used] = by[h] ?? [0, 0]
          return (
            <span key={h} style={{ '--i': i }} title={`${h} h : ${fmtDuration(reserved)} réservées, ${fmtDuration(used)} utilisées`}>
              <i style={{ height: `${(reserved / top) * 100}%` }} /><i style={{ height: `${(used / top) * 100}%` }} />
            </span>
          )
        })}
      </div>
      <div className="chart-x num" aria-hidden="true">{hours.map((h, i) => <span key={h}>{i % every ? '' : `${h} h`}</span>)}</div>
      <span className="muted" style={{ fontSize: 12, lineHeight: 1.45 }}>
        {!filled.length ? 'Aucune réservation ni présence sur cette période.'
          : low ? 'Mesures insuffisantes : les minutes utilisées sont sous-estimées.'
            : days > 1 ? `Par heure de la journée, cumul sur ${days} jours.` : 'Par heure de la journée.'}
      </span>
    </div>
  )
}

// Sheet of an expanded comparison row: figures from the company call, hourly bars loaded on demand.
function Sheet({ sp, q, days, open }) {
  const [hourly, setHourly] = useState({})
  useEffect(() => {
    let alive = true
    api.get(`/spaces/${sp.id}/insights?${q}`).then((d) => alive && setHourly({ q, data: d.hourly }), (error) => alive && setHourly({ q, error }))
    return () => { alive = false }
  }, [sp.id, q])
  const k = sp.kpis
  const shown = hourly.q === q ? hourly : {}
  return (
    <div className="sheet" id={`sheet-${sp.id}`}>
      <dl>
        <dt>Espace</dt>
        <dd>{[SPACE_TYPES[sp.type], `${sp.capacity} place${sp.capacity > 1 ? 's' : ''}`, ...(sp.equipment ?? [])].join(' · ')}</dd>
        {DURATIONS.map(([key, label]) => <Fragment key={key}><dt>{label}</dt><dd className="num">{fmtDuration(k[key])}</dd></Fragment>)}
        <dt>Réservations sans personne</dt>
        <dd className="num">{k.evaluated_count ? `${k.no_show_count} sur ${k.evaluated_count}` : 'aucune'}</dd>
        <dt>Mesures</dt>
        <dd>{k.coverage_pct == null ? '—' : `${sp.reliable ? 'fiables' : 'insuffisantes'}, ${pct(k.coverage_pct)} des heures ouvrées`}</dd>
      </dl>
      {shown.data ? <HourChart hourly={shown.data} days={days} low={!sp.reliable} open={open} />
        : shown.error ? <span className="muted" style={{ fontSize: 13 }}>{errorText(shown.error)}</span>
          : <Loader label="Chargement des heures" />}
    </div>
  )
}

// [tile colour class, state in words] of a space; a space with no device has no state to show.
function tileOf(sp, hasDevice) {
  const r = sp.current_reservation
  if (!hasDevice) return ['', 'sans boîtier']
  switch (sp.space_state) {
    case 'free': return ['free', 'libre']
    case 'awaiting_presence': return ['wait', r?.release_at ? `attendue avant ${fmtTime(r.release_at)}` : 'attendue']
    case 'occupied_reserved': return ['busy', r ? `jusqu’à ${fmtTime(r.end_at)}` : 'occupée']
    case 'occupied_unreserved': return ['busy', 'occupée sans réservation']
    case 'sealed': return ['', 'boîtier scellé']
    default: return ['', 'boîtier hors ligne']
  }
}

function todo(d) {
  const st = deviceState(d)
  if (st === 'new') return [`${d.id} à affecter et desceller`, `Scellé, non affecté · apparu ${fmtAgo(d.first_seen_at)}`]
  if (st === 'sealed') return [`Boîtier de ${d.space.name} scellé`, 'La présence n’y est pas mesurée : aucune libération automatique.']
  return [`${d.space?.name ?? d.id} hors ligne`, `Dernière connexion ${fmtAgo(d.last_seen_at)}.`]
}

const SUGGESTIONS = [
  'Quelle salle a le plus de réservations sans personne ce mois-ci\u00a0?',
  'Quels espaces sont utilisés sans réservation\u00a0?',
  'L’occupation progresse-t-elle par rapport au mois dernier\u00a0?',
  'Que me conseilles-tu pour mieux utiliser mes salles\u00a0?',
]
const MAX_TURNS = 5
const plural = (n, word) => `${n} ${word}${n > 1 ? 's' : ''}`

// Source pills of an answer, duplicates merged: "Chiffres du 1er au 30 nov.", "5 espaces".
const pills = (sources) => [...new Set(sources.flatMap((s) => [s.period && `Chiffres ${fmtPeriod(s.period)}`, plural(s.spaces, 'espace')]).filter(Boolean))]

// Question panel. `conv` is null for a new conversation. `fresh(c)` swaps the conversation and remounts the panel,
// which aborts a question still waiting; answers only call setConv, so the live region survives them.
function Ask({ conv, setConv, fresh }) {
  const [text, setText] = useState('')
  const [pending, setPending] = useState(null)
  const [error, setError] = useState(null)
  const [said, setSaid] = useState('')
  const abort = useRef(null)
  const thread = useRef(null)
  const panel = useRef(null)
  const input = useRef(null)
  const turns = conv?.turns ?? []
  const remaining = conv?.remaining ?? MAX_TURNS
  const closed = remaining === 0 || error?.code === 'CONVERSATION_NOT_FOUND'

  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => {
    thread.current?.scrollTo({ top: thread.current.scrollHeight })
  }, [turns.length, pending])

  async function send(question) {
    question = question.trim()
    if (!question || pending) return
    abort.current = new AbortController()
    setPending(question)
    setError(null)
    setText('')
    try {
      // nginx's 60 s proxy_read_timeout is the ceiling: give up just before it answers 504.
      const r = await api.post('/ai/ask', { conversation_id: conv?.id, question }, false, { signal: abort.current.signal, timeout: 55000 })
      setConv({ id: r.conversation_id, remaining: r.remaining, turns: [...turns, { question, answer: r.answer, sources: r.sources }] })
      setSaid(r.answer)
    } catch (e) {
      setText(question)
      if (e.code !== 'CANCELLED') setError(e)
      // Another tab may have taken the last question: show the conversation as stored.
      if (e.code === 'CONVERSATION_FULL' && conv) api.get(`/ai/conversations/${conv.id}`).then(setConv, () => {})
    } finally {
      setPending(null)
      // Back to the field, unless the user moved focus elsewhere on the page meanwhile.
      const at = document.activeElement
      if (!at || at === document.body || panel.current?.contains(at)) input.current?.focus()
    }
  }

  return (
    <section className="card ask" aria-labelledby="ask-h" ref={panel}>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: '4px 10px' }}>
        <h2 id="ask-h" style={{ fontSize: 15 }}>Poser une question</h2>
        <span className="muted" style={{ fontSize: 12 }}>Assistant IA, sur les chiffres de votre entreprise</span>
        {conv && !closed && <button type="button" className="link tap" style={{ marginLeft: 'auto' }} onClick={() => fresh(null)}>Nouvelle conversation</button>}
      </div>
      <p className="sr-only" aria-live="polite">{said}</p>
      {(turns.length > 0 || pending) && (
        <div className="thread" ref={thread}>
          {turns.map((t, i) => (
            <Fragment key={i}>
              <p className="ask-q">{t.question}</p>
              <div className="ask-a">
                {t.answer}
                {t.sources.length > 0 && <span className="srcs" aria-label="Sources">{pills(t.sources).map((p) => <span key={p} className="src">{p}</span>)}</span>}
              </div>
            </Fragment>
          ))}
          {pending && <p className="ask-q">{pending}</p>}
        </div>
      )}
      {/* Outside the scrolled thread, so its growing text and button stay in view. */}
      {pending && (
        <div className="ask-a">
          <RequestWait title="L’assistant consulte vos chiffres…" after="Le serveur peut terminer la réponse malgré l’arrêt : elle apparaîtra dans l’onglet Conversations."
            onCancel={() => abort.current.abort()} />
        </div>
      )}
      {error && <p className="ask-err" role="alert">{assistantErrorText(error)}</p>}
      {closed ? (
        <Button variant="p" onClick={() => fresh(null)} style={{ alignSelf: 'flex-start' }}>Nouvelle conversation</Button>
      ) : <>
        <form className="ask-f" onSubmit={(e) => { e.preventDefault(); send(text) }}>
          {/* readOnly, not disabled, so focus stays in the field while waiting */}
          <input ref={input} className="input" value={text} onChange={(e) => setText(e.target.value)} maxLength={500} readOnly={!!pending}
            placeholder="Ex. : quel espace est le moins utilisé ?" aria-label="Votre question" />
          <Button variant="p" type="submit" disabled={!!pending || !text.trim()}>Envoyer</Button>
        </form>
        {!pending && !turns.length && (
          <div className="sugs" aria-label="Exemples de questions">
            {SUGGESTIONS.map((s) => <button key={s} type="button" className="chip" onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
      </>}
      <span className="limit">{plural(remaining, 'question')} {remaining > 1 ? 'restantes' : 'restante'} dans cette conversation · réponses générées par IA, à vérifier{"\u00a0"}; conseils indicatifs</span>
    </section>
  )
}

// "aujourd’hui", "hier", else "28 nov."
const when = (iso) => ({ 'AUJ.': 'aujourd’hui', HIER: 'hier' })[dayLabel(iso)] ?? fmtDayMonth(iso)

// The FM's own conversations, newest first; a click reopens one in the question panel.
function Conversations({ onOpen }) {
  const [list, setList] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    api.get('/ai/conversations').then(setList, setError)
  }, [])
  const open = (id) => api.get(`/ai/conversations/${id}`).then(onOpen, setError)

  return (
    <>
      <section className="card rows" aria-labelledby="conv-h">
        <h2 id="conv-h" style={{ fontSize: 15, padding: '14px 18px 8px' }}>Vos conversations</h2>
        {error && <p className="ask-err" role="alert" style={{ padding: '0 18px 12px' }}>{assistantErrorText(error)}</p>}
        {!list ? (!error && <Loader label="Chargement des conversations" />)
          : !list.length ? <p className="muted" style={{ margin: 0, padding: '4px 18px 14px', fontSize: 13 }}>Aucune conversation pour l’instant : posez une question depuis la vue d’ensemble.</p>
            : <>
              <div className="hl conv head" aria-hidden="true">
                <span>Première question</span><span className="wide-only">Date</span><span className="r wide-only">Questions</span><span />
              </div>
              {list.map((c) => (
                <button key={c.id} type="button" className="hl conv row" onClick={() => open(c.id)}>
                  <span style={{ overflowWrap: 'anywhere' }}>
                    {c.first_question}
                    <small className="conv-n">{when(c.created_at)} · {c.turns} / {MAX_TURNS}</small>
                  </span>
                  <span className="num wide-only">{when(c.created_at)}</span>
                  <span className="r num wide-only">{c.turns} / {MAX_TURNS}<span className="sr-only"> questions</span></span>
                  <Icon d="M5 12h14M13 6l6 6-6 6" size={14} style={{ color: GREY }} />
                </button>
              ))}
            </>}
      </section>
      <p className="limit" style={{ margin: 0 }}>Seul vous voyez vos conversations. Conservées 90 jours.</p>
    </>
  )
}

// Company figures from GET /insights/company (computed once per period choice, no polling), then the live
// state and the devices to handle, polled every 5 s.
export function Dashboard() {
  const live = usePolling(loadLive, 5000)
  const [period, setPeriod] = useState('7d')
  const [company, setCompany] = useState({})
  const [tries, setTries] = useState(0)
  const [hours, setHours] = useState(null)
  const [open, setOpen] = useState(null)
  const [tab, setTab] = useState('ov')
  const [conv, setConv] = useState(null)
  const [askKey, setAskKey] = useState(0)

  const fresh = (c) => {
    setConv(c)
    setAskKey((k) => k + 1)
  }
  const reopen = (c) => {
    fresh(c)
    setTab('ov')
    requestAnimationFrame(() => document.getElementById('ask-h')?.scrollIntoView({ block: 'nearest' }))
  }

  useEffect(() => {
    api.get('/settings').then(setHours, () => {}) // the opening-hours line is left out when it fails
  }, [])
  useEffect(() => {
    let alive = true
    api.get(`/insights/company?${bounds(PERIODS[period][1])}`)
      .then((data) => alive && setCompany({ key: `${period}|${tries}`, data }), (error) => alive && setCompany({ key: `${period}|${tries}`, error }))
    return () => { alive = false }
  }, [period, tries])

  const header = (
    <PageHeader title="Tableau de bord">
      <select className="input" aria-label="Période" value={period} onChange={(e) => setPeriod(e.target.value)}>
        {Object.entries(PERIODS).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
      </select>
    </PageHeader>
  )
  if (!live.data) return <>{header}{live.error ? <EmptyState title="Chargement impossible">{errorText(live.error)}</EmptyState> : <Loader label="Chargement du tableau de bord" />}</>
  if (!live.data.spaces.length) {
    return <>{header}<EmptyState title="Aucun espace" actions={<Link to="/admin/spaces" className="btn btn-p">Ajouter un espace</Link>}>
      Créez un espace et affectez-lui un boîtier pour suivre son occupation.
    </EmptyState></>
  }

  const { spaces, devices } = live.data
  const current = company.key === `${period}|${tries}`
  const ins = current ? company.data : null
  const failed = current ? company.error : null
  const figures = ins && !['closed', 'no_data'].includes(ins.status)
  const t = ins?.totals
  const before = ins?.previous_totals
  const pending = devices.filter((d) => TODO.includes(deviceState(d))).sort((a, b) => TODO.indexOf(deviceState(a)) - TODO.indexOf(deviceState(b)))
  const equipped = new Set(devices.map((d) => d.space?.id))
  const liveById = Object.fromEntries(spaces.map((sp) => [sp.id, sp]))
  const dotOf = (id) => (equipped.has(id) ? (SPACE_STATES[liveById[id]?.space_state] ?? SPACE_STATES.unknown)[1] : GREY)
  const active = spaces.filter((sp) => sp.is_active !== false)
  const floors = [...new Set(active.map((sp) => sp.floor))].sort((a, b) => a - b)
  // A string, so the open sheet's effect does not refetch on every live poll.
  const q = ins && String(new URLSearchParams({ from: ins.period.from, to: ins.period.to }))

  return (
    <>
      {header}
      {(hours || figures) && (
        <p className="lbl" style={{ margin: '-12px 0 0', lineHeight: 1.6 }}>
          {hours && `Heures ouvrées de l’entreprise : ${openHours(hours)}`}
          {hours && figures && t.coverage_pct != null && ' · '}
          {figures && t.coverage_pct != null && <>
            mesures fiables sur {pct(t.coverage_pct)} de la période{' '}
            {before.coverage_pct != null && <Delta d={Math.round(t.coverage_pct - before.coverage_pct)} good fmt={pts} />}
          </>}
        </p>
      )}
      <div className="ptabs" role="tablist" aria-label="Vues du tableau de bord">
        {[['ov', 'Vue d’ensemble'], ['cv', 'Conversations']].map(([key, label]) => (
          <button key={key} type="button" className="ptab" role="tab" id={`tab-${key}`} aria-selected={tab === key} aria-controls={`panel-${key}`}
            onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>

      {tab === 'cv' && (
        <div id="panel-cv" role="tabpanel" aria-labelledby="tab-cv" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <Conversations onOpen={reopen} />
        </div>
      )}
      {/* Kept mounted behind the Conversations tab, so a question still waiting is not lost. */}
      <div id="panel-ov" role="tabpanel" aria-labelledby="tab-ov" style={{ display: tab === 'ov' ? 'flex' : 'none', flexDirection: 'column', gap: 18 }}>
        {figures && (
          <section className="kpis" aria-label="Indicateurs">
            {DURATIONS.map(([key, label, color, good]) => (
              <div key={key} className="card kpi">
                <Swatch color={color}>{label}</Swatch>
                <b className="num"><Count value={t[key]} format={dur} /></b>
                <span className="muted num" style={{ fontSize: 12, lineHeight: 1.6 }}>
                  <Delta d={t[key] - before[key]} good={good} />{' '}
                  {key === 'occupied_unreserved_min' ? 'espaces pris sans réserver' : ofReserved(t, key)}
                </span>
              </div>
            ))}
          </section>
        )}

        <div className="cols-2">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            {!ins ? (
              failed ? <EmptyState title="Indicateurs indisponibles" actions={<button type="button" className="link tap" style={{ fontSize: 13 }} onClick={() => setTries((n) => n + 1)}>Réessayer</button>}>{errorText(failed)}</EmptyState>
                : <section className="card" style={{ padding: '0 18px' }}><Loader label="Calcul des indicateurs de l’entreprise" /></section>
            ) : ins.status === 'closed' ? (
              <EmptyState title="Jour non ouvré">Aucune heure ouvrée sur cette période : les indicateurs reprennent au prochain jour ouvré.</EmptyState>
            ) : ins.status === 'no_data' ? (
              <EmptyState title="Pas encore de mesures sur cette période." />
            ) : <>
              <section className="card" aria-labelledby="syn-h" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: '4px 10px' }}>
                  <h2 id="syn-h" style={{ fontSize: 15 }}>{PERIODS[period][2]}</h2>
                  <span className="muted" style={{ fontSize: 12 }}>Calculée automatiquement à partir des mesures</span>
                </div>
                <p className="syn" style={{ margin: 0, fontSize: 15, lineHeight: 1.6 }}>
                  {ins.summary.map((s, i) => <Fragment key={i}>{i > 0 && ' '}<span className={s.tone ?? undefined}>{s.text}</span></Fragment>)}
                </p>
                {ins.recommendations.length > 0 && (
                  <ul className="recs" aria-label="Recommandations">
                    {ins.recommendations.map((r, i) => <li key={i} className={r.level}>{r.text}</li>)}
                  </ul>
                )}
              </section>

              {ins.spaces.length > 0 && (
                <section className="card rows" aria-labelledby="cmp-h">
                  <h2 id="cmp-h" style={{ fontSize: 15, padding: '14px 18px 8px' }}>Comparaison des espaces</h2>
                  <div className="hl cmp head" aria-hidden="true">
                    <span>Espace</span><span className="wide-only">Répartition des heures ouvrées</span>
                    <span className="r wide-only">Sans pers.</span><span className="r" title="Part du temps réservé occupée">Occup.</span><span />
                  </div>
                  {ins.spaces.map((sp) => (
                    <Fragment key={sp.id}>
                      <button type="button" className="hl cmp row" aria-expanded={open === sp.id} aria-controls={open === sp.id ? `sheet-${sp.id}` : undefined}
                        onClick={() => setOpen(open === sp.id ? null : sp.id)}>
                        <span className="cmp-n"><LiveDot color={dotOf(sp.id)} quiet={dotOf(sp.id) === GREY} />{sp.name}<small>{SHORT_TYPES[sp.type]}</small></span>
                        <Bar k={sp.kpis} />
                        <span className={`r num wide-only${sp.kpis.no_show_count >= 3 ? ' hot' : ''}`}>
                          {sp.kpis.no_show_count}<span className="sr-only"> réservation{sp.kpis.no_show_count > 1 ? 's' : ''} sans personne</span>
                        </span>
                        <span className="r"><Share v={sp.kpis.used_pct} reliable={sp.reliable} /></span>
                        <Icon d="M6 9l6 6 6-6" size={14} className="chev" />
                      </button>
                      {open === sp.id && <Sheet sp={sp} q={q} days={PERIODS[period][1]} open={hours} />}
                    </Fragment>
                  ))}
                  <div className="legend">
                    {DURATIONS.map(([key, label, color]) => <Swatch key={key} color={color}>{label}</Swatch>)}
                    <Swatch color={UNMEASURED}>Non mesuré</Swatch>
                  </div>
                </section>
              )}
            </>}
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Ask key={askKey} conv={conv} setConv={setConv} fresh={fresh} />
            <section className="card" aria-labelledby="now-h" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 8 }}>
              <h2 id="now-h" style={{ fontSize: 15 }}>En ce moment</h2>
              {floors.map((floor) => (
                <div key={floor} role="group" aria-label={floorLabel(floor)} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <span className="muted" style={{ fontSize: 12 }}>{floorLabel(floor)}</span>
                  <div className="tiles">
                    {active.filter((sp) => sp.floor === floor).map((sp) => {
                      const [tone, state] = tileOf(sp, equipped.has(sp.id))
                      return <Link key={sp.id} to={`/admin/spaces?id=${sp.id}`} className={`tile ${tone}`}>{sp.name}<small>{state}</small></Link>
                    })}
                  </div>
                </div>
              ))}
              {!active.length && <span className="muted" style={{ fontSize: 13 }}>Aucun espace en service.</span>}
            </section>
            <section className="card" aria-labelledby="todo-h" style={{ padding: '8px 0' }}>
              <h2 id="todo-h" style={{ fontSize: 15, padding: '12px 18px 6px' }}>À traiter</h2>
              {pending.length ? (
                <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
                  {pending.map((d) => {
                    const [title, detail] = todo(d)
                    return (
                      <li key={d.id}>
                        <Link to={`/admin/devices?id=${encodeURIComponent(d.id)}`} className="row" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '11px 18px', color: '#0E1726' }}>
                          <span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: '50%', flex: 'none', background: DEVICE_STATES[deviceState(d)][1] }} />
                          <span style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, lineHeight: 1.35 }}>
                            <span style={{ fontSize: 13, fontWeight: 500, overflowWrap: 'anywhere' }}>{title}</span>
                            <span className="muted" style={{ fontSize: 12 }}>{detail}</span>
                          </span>
                          <Icon d="M5 12h14M13 6l6 6-6 6" size={14} style={{ color: GREY, flex: 'none' }} />
                        </Link>
                      </li>
                    )
                  })}
                </ul>
              ) : <p className="muted" style={{ margin: 0, padding: '4px 18px 14px', fontSize: 13, lineHeight: 1.5 }}>Rien à traiter : tous les boîtiers sont affectés, descellés et en ligne.</p>}
            </section>
          </div>
        </div>
      </div>
    </>
  )
}
