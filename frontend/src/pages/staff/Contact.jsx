import { useCallback } from 'react'
import { api } from '../../api.js'
import { errorText } from '../../messages.js'
import { Link, useRoute } from '../../router.jsx'
import { toParis } from '../../time.js'
import { usePolling } from '../../usePolling.js'
import { EmptyState } from '../../ui/EmptyState.jsx'
import { Icon } from '../../ui/Icon.jsx'
import { Loader } from '../../ui/Loader.jsx'
import { initials, PageHeader } from '../../ui/Shell.jsx'
import { dayDiff } from './series.js'
import './staff.css'

const MAIL = 'M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM3 7l9 6 9-6'
const PHONE = 'M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2'

// [text, colour] of a last_seen_at, in Paris calendar days.
function seen(iso) {
  if (!iso) return ['Jamais connecté', '#5B6676']
  const n = dayDiff(toParis(new Date(iso)).date, toParis(new Date()).date)
  return n <= 0 ? ['Vu aujourd’hui', '#0F5E32'] : [`Vu il y a ${n} jour${n > 1 ? 's' : ''}`, '#5B6676']
}

export function Contact() {
  const org = useRoute().query.get('org')
  const path = `/platform/companies/${encodeURIComponent(org ?? '')}`
  const load = useCallback(() => (org ? Promise.all([api.get(path), api.get(`${path}/contacts`)]) : Promise.resolve(null)), [org, path])
  const { data, error } = usePolling(load, 60000)
  if (!org) return <><PageHeader title="Contact" /><EmptyState title="Aucune entreprise choisie"><Link to="/clients">Choisir un client</Link></EmptyState></>

  const name = data?.[0].name
  const crumb = <><Link to="/clients">Clients</Link> / {name ? <Link to={`/clients?org=${encodeURIComponent(org)}`}>{name}</Link> : '…'} / Contact</>
  if (!data) return <><PageHeader title="Contact" crumb={crumb} />{error ? <EmptyState title="Chargement impossible">{errorText(error)}</EmptyState> : <Loader label="Chargement des contacts" />}</>

  const contacts = data[1]
  return (
    <>
      <PageHeader title={`Contact ${name}`} crumb={crumb} />
      <span className="muted" style={{ fontSize: 13 }}>Les facility managers de l’entreprise, repris de leur compte OptiSpace.</span>
      {contacts.length === 0
        ? <EmptyState title="Aucun contact">Aucun FM n’est encore connecté pour cette entreprise.</EmptyState>
        : (
          <section className="card rows" aria-label="Facility managers">
            {contacts.map((p) => {
              const [text, color] = seen(p.last_seen_at)
              return (
                <div key={p.email ?? p.name} className="hl sc-ctc">
                  <span className="avatar" aria-hidden="true">{initials(p.name || p.email || '?')}</span>
                  <span className="stack" style={{ gap: 4, minWidth: 0 }}>
                    <b style={{ fontSize: 15 }}>{p.name || p.email}</b>
                    <span className="muted" style={{ fontSize: 13 }}>{[p.email, p.phone ?? 'Téléphone non renseigné'].filter(Boolean).join(' · ')}</span>
                    <span style={{ fontSize: 12, color }}>{text}</span>
                  </span>
                  <span className="acts">
                    {p.email && <a className="btn btn-s" href={`mailto:${p.email}`}><Icon d={MAIL} />Écrire</a>}
                    {p.phone && <a className="btn btn-s" href={`tel:${p.phone.replace(/\s/g, '')}`}><Icon d={PHONE} />Appeler</a>}
                  </span>
                </div>
              )
            })}
          </section>
        )}
      <span className="muted" style={{ fontSize: 12 }}>Nom, e-mail et téléphone viennent du compte de chaque FM ; seul le staff OptiSpace voit cette page.</span>
    </>
  )
}
