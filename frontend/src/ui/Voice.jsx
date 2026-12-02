import { useEffect, useId, useRef, useState } from 'react'
import { Button } from './Button.jsx'

// Absent on Firefox: the mic button is not rendered there.
export const SpeechRecognition = typeof window === 'undefined' ? undefined : window.SpeechRecognition || window.webkitSpeechRecognition

const ERRORS = {
  denied: ['Micro inaccessible', 'Autorisez le micro dans le navigateur, ou écrivez votre demande.'],
  silent: ['Je n’ai rien entendu', 'Réessayez en parlant après le signal bleu.'],
  network: ['Reconnaissance vocale indisponible', 'Écrivez votre demande.'],
}
// Any other error (language-not-supported, ...) maps to 'network'.
const KIND = { 'not-allowed': 'denied', 'service-not-allowed': 'denied', 'audio-capture': 'denied', 'no-speech': 'silent', network: 'network' }
const TITLES = { wait: 'Un instant…', listen: 'Parlez, je vous écoute', search: 'Je cherche…' }

// The OptiSpace mark (public/optispace.svg) with its parts exposed to CSS (.v-dot, .v-s).
function Mark() {
  return (
    <svg viewBox="180 180 640 640" aria-hidden="true">
      <defs>
        <mask id="v-ms" maskUnits="userSpaceOnUse" x="0" y="0" width="1000" height="1000">
          <rect width="1000" height="1000" fill="#fff" />
          <polygon points="456.7,500 543.3,500 475,774 388.4,774" fill="#000" stroke="#000" strokeWidth="20" />
        </mask>
        <mask id="v-mi" maskUnits="userSpaceOnUse" x="0" y="0" width="1000" height="1000">
          <rect width="1000" height="1000" fill="#fff" />
          <path d="M440.3 483.4A116 116 0 0 0 500 500A116 116 0 0 1 580 532" fill="none" stroke="#000" strokeWidth="104" />
        </mask>
      </defs>
      <circle className="v-dot" cx="500" cy="384" r="52" />
      <path className="v-s" pathLength="1" d="M616 384A116 116 0 1 0 500 500A116 116 0 1 1 384 616" fill="none" stroke="#09234A" strokeWidth="84" mask="url(#v-ms)" />
      <polygon points="456.7,500 543.3,500 475,774 388.4,774" fill="#38B6FF" mask="url(#v-mi)" />
      <path className="v-s" pathLength="1" d="M440.3 483.4A116 116 0 0 0 500 500A116 116 0 0 1 580 532" fill="none" stroke="#09234A" strokeWidth="84" />
    </svg>
  )
}

// Listening screen. onText(text, live) runs the search and resolves when done; live() turns false once
// the user cancelled, so a late answer must be dropped. The dialog calls onClose itself after the search.
export function VoiceDialog({ open, onText, onClose }) {
  const ref = useRef(null)
  const recRef = useRef(null)
  const id = useId()
  const [run, setRun] = useState(0) // bumped by Réessayer
  const [phase, setPhase] = useState('wait') // wait | listen | search | error
  const [loud, setLoud] = useState(false)
  const [err, setErr] = useState('silent')
  const [heard, setHeard] = useState({ final: '', interim: '' })

  useEffect(() => {
    const d = ref.current
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])

  useEffect(() => {
    if (!open) return
    let dead = false
    const live = () => !dead
    let final = ''
    let failed = false
    let latest = '' // interim text, used when no result was marked final
    setPhase('wait'); setLoud(false); setHeard({ final: '', interim: '' })
    const rec = new SpeechRecognition()
    recRef.current = rec
    rec.lang = 'fr-FR'; rec.interimResults = true; rec.continuous = false; rec.maxAlternatives = 1
    const fail = (kind) => { failed = true; setErr(kind); setPhase('error') }
    rec.onaudiostart = () => setPhase('listen')
    const heardIt = () => setPhase((p) => (p === 'wait' ? 'listen' : p)) // Safari may skip onaudiostart
    rec.onspeechstart = () => { heardIt(); setLoud(true) }
    rec.onspeechend = () => setLoud(false)
    rec.onresult = (e) => {
      heardIt()
      let interim = ''
      final = ''
      for (let i = 0; i < e.results.length; i++) {
        if (e.results[i].isFinal) final += e.results[i][0].transcript
        else interim += e.results[i][0].transcript
      }
      latest = interim
      setHeard({ final: final.trim(), interim })
    }
    rec.onerror = (e) => { if (live() && e.error !== 'aborted') fail(KIND[e.error] ?? 'network') } // 'aborted' is our own cancel
    // onend always follows the result or the error: the final text is handed over here.
    rec.onend = async () => {
      if (!live() || failed) return
      setLoud(false)
      final = (final || latest).trim()
      if (!final) return fail('silent')
      setPhase('search')
      await onText(final, live)
      if (live()) onClose()
    }
    try { rec.start() } catch { fail('denied') }
    return () => { dead = true; rec.abort() }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- onText/onClose change every render; a run is tied to open and Réessayer
  }, [open, run])

  const listening = phase === 'listen'
  const [title, hint] = phase === 'error' ? ERRORS[err] : [TITLES[phase], phase === 'wait' ? 'Autorisez le micro si le navigateur le demande.' : null]
  const orb = ['v-orb', (phase === 'wait' || phase === 'error') && 'idle', listening && 'live', listening && loud && 'loud', phase === 'search' && 'draw'].filter(Boolean).join(' ')

  return (
    <dialog ref={ref} className="modal voice" aria-labelledby={id}
      onCancel={(e) => e.stopPropagation()}
      onClose={(e) => { e.stopPropagation(); if (open) onClose() }}>
      <div className="v-body">
        <div className={orb}><i className="v-rg" /><i className="v-rg" /><i className="v-rg" /><span className="v-disc" /><Mark /></div>
        <h2 id={id} role="status" className={phase === 'error' && err === 'denied' ? 'v-err' : undefined}>{title}</h2>
        {hint && <p className="muted v-hint">{hint}</p>}
        {(listening || phase === 'search') && <p className="v-heard">{heard.final}{heard.final && heard.interim && ' '}<span>{heard.interim}</span></p>}
      </div>
      <div className="v-acts">
        {phase === 'error' ? <>
          <Button onClick={onClose}>Fermer</Button>
          <Button variant="p" onClick={() => setRun((r) => r + 1)}>Réessayer</Button>
        </> : <>
          <Button onClick={onClose}>Annuler</Button>
          {listening && <Button variant="p" onClick={() => recRef.current.stop()}>Terminer</Button>}
        </>}
      </div>
    </dialog>
  )
}
