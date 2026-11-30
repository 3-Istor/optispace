import { useEffect, useState } from 'react'
import { Button } from './Button.jsx'

export function RequestWait({ report = false, analysis = false, onCancel }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const started = Date.now()
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000)
    return () => clearInterval(timer)
  }, [])
  return <div className="report-message report-loading">
    <strong role="status">{report ? 'Votre rapport se prépare…' : analysis ? 'L’analyse de cette salle se prépare…' : 'Calcul en cours…'}</strong>
    <span>{seconds} s écoulées. {report ? 'Les mesures, l’analyse et le PDF sont préparés par le serveur.' : analysis ? 'Les écarts mesurés sont examinés pour proposer des vérifications.' : 'Les indicateurs sont calculés sur le périmètre choisi.'}</span>
    {seconds >= 10 && <p>La demande prend plus de temps. Le dernier résultat reste disponible. Aucune progression chiffrée n’est estimée.</p>}
    <Button onClick={onCancel}>Arrêter d’attendre</Button>
    <small>Le traitement serveur peut continuer. {report ? 'Un rapport terminé pourra être retrouvé dans l’historique.' : 'Les indicateurs restent accessibles après la demande.'}</small>
  </div>
}
