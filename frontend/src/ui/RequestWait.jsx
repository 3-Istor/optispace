import { useEffect, useState } from 'react'
import { Button } from './Button.jsx'

// Wait for a long server call: elapsed time, no made-up progress, and a way to stop waiting.
// Stopping only drops the answer in the browser; the server may still finish the request.
export function RequestWait({ title = 'Demande en cours…', after = 'Le serveur peut terminer la demande malgré l’arrêt.', onCancel }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const started = Date.now()
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <div className="req-wait">
      <strong role="status">{title}</strong>
      <span className="muted">{seconds} s écoulées.{seconds >= 10 && ' La demande prend plus de temps que d’habitude.'}</span>
      <Button onClick={onCancel}>Arrêter d’attendre</Button>
      <small className="muted">{after}</small>
    </div>
  )
}
