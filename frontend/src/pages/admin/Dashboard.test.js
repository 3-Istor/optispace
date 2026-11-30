import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

globalThis.window = { addEventListener() {}, matchMedia() { return { matches: false } } }
const server = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
try {
  const { RoomAnalysisContent, RoomAnalysis } = await server.ssrLoadModule('/src/pages/admin/RoomAnalysis.jsx')
  const action = { id: 'room:RESERVED_EMPTY', room_id: 'room', room_name: 'Atelier', kind: 'RESERVED_EMPTY',
    title: 'Examiner les créneaux réservés mais vides', evidence: '4320 minutes vides sur 4800 minutes réservées observables (90.0 %).',
    action: 'Relire les créneaux et tester un rappel ciblé.', follow_up: 'Suivre la part réservée vide sur les mêmes horaires.' }
  const report = {
    period: { from: '2026-11-01T00:00:00+01:00', to: '2026-11-30T16:15:00+01:00' },
    source_mode: 'simulated', summary: { provider_status: 'not_requested' },
    totals: { observed_min: 10800, period_min: 11235, unknown_min: 435, coverage_pct: 96.128,
      occupied_min: 480, occupancy_pct: 4.444, reserved_empty_min: 4320, reserved_observed_min: 4800,
      reserved_empty_pct: 90, unreserved_min: 0, unreserved_pct: 0 },
    calendar_coverage: { coverage_pct: 25.272 },
    rooms: [{ id: 'room', current: { reserved_empty_pct: 90 } }],
    trend: [{ date: '2026-11-20', reserved_empty_min: 60 }, { date: '2026-11-23', reserved_empty_min: 240 }],
    recommendations: [action], eligible_actions: [action],
  }
  const render = (data, period = '30d') => renderToStaticMarkup(createElement(RoomAnalysisContent, { report: data, period, onPeriodChange() {} }))
  const rules = render(report)
  assert.match(rules, /72 h sur 80 h réservées observables/)
  assert.match(rules, /96,1 %/)
  assert.match(rules, /nuits et week-ends compris.*25,3 %/)
  assert.match(rules, /Les constats sont prêts/)
  assert.match(rules, /<details[^>]*open=""/)
  assert.match(rules, /Indicateur de suivi/)
  assert.ok(rules.indexOf('23 nov.') < rules.indexOf('20 nov.'))
  assert.doesNotMatch(rules, /Analyse et étapes proposées par Groq|boîtier/)
  const authored = render({ ...report, summary: { provider_status: 'ready', mode: 'llm_assisted', model_version: 'test-model' },
    analysis: { overview: 'Examiner les créneaux récurrents avant un rappel ciblé.', caution: 'La présence est binaire.',
      recommendations: [{ action_id: action.id, rationale: 'Cet écart concerne les créneaux réservés.',
        steps: ['Relire les occurrences avec le responsable de la salle.'], check: 'Comparer la part réservée vide après le test.' }] } })
  assert.match(authored, /Analyse et étapes proposées par Groq/)
  assert.match(authored, /Relire les occurrences/)
  assert.match(authored, /À vérifier ensuite/)
  assert.match(authored, /Aucune réservation n’est modifiée/)
  assert.doesNotMatch(authored, /Les constats sont prêts/)
  const unavailable = render({ ...report, summary: { provider_status: 'unavailable' } })
  assert.match(unavailable, /n’a pas été obtenue ou acceptée/)
  assert.match(unavailable, /72 h vides sur 80 h/)
  const empty = { ...report, totals: { ...report.totals, observed_min: 0 } }
  assert.match(render(empty, 'today'), /Consulter les 7 derniers jours/)
  assert.match(render(empty, '7d'), /Consulter les 30 derniers jours/)
  assert.doesNotMatch(render(empty), /90 %|Journées à examiner|boîtier/)
  assert.match(render({ ...empty, totals: { period_min: 0 } }), /Aucune plage dans les horaires choisis/)
  assert.match(render({ ...report, recommendations: [], eligible_actions: [] }), /L’IA n’a pas été sollicitée/)
  const initial = renderToStaticMarkup(createElement(RoomAnalysis, { period: '7d', onPeriodChange() {} }))
  assert.match(initial, /disabled=""[^>]*>Analyser cette salle/)
  assert.match(initial, /Heure de Paris/)
  assert.match(initial, /Calcul des indicateurs en cours/)
  console.log('Room decision analysis states and evidence ok')
} finally {
  await server.close()
  delete globalThis.window
}
