import { useEffect, useState } from 'react'
import { api } from './api.js'
import { Link, navigate, useRoute } from './router.jsx'
import { Dashboard } from './pages/admin/Dashboard.jsx'
import { Devices } from './pages/admin/Devices.jsx'
import { Settings } from './pages/admin/Settings.jsx'
import { Spaces } from './pages/admin/Spaces.jsx'
import { EnrollDevice } from './pages/admin/Installation.jsx'
import { ErrorPage } from './pages/Errors.jsx'
import { Clients } from './pages/staff/Clients.jsx'
import { Contact } from './pages/staff/Contact.jsx'
import { Overview } from './pages/staff/Overview.jsx'
import { MyReservations } from './pages/MyReservations.jsx'
import { Profile } from './pages/Profile.jsx'
import { Reserve } from './pages/Reserve.jsx'
import { Loader } from './ui/Loader.jsx'
import { configureTiming } from './time.js'
import { Shell } from './ui/Shell.jsx'
import { Toaster } from './ui/Toast.jsx'

// Old NFC links keep working: the box panel now lives in Spaces.
function Redirect({ to }) {
  useEffect(() => navigate(to, { replace: true }), [to])
  return null
}
function InstallRedirect() { return <Redirect to={'/admin/spaces' + location.search} /> }

// path -> page component, rendered as <Page me={me} setMe={setMe} />.
const ROUTES = { '/': Reserve, '/reservations': MyReservations, '/profile': Profile }
// Served to role facility_manager only (the backend enforces it anyway); /admin/* is a 403 page for employees, not found for staff.
// Staff (OptiSpace devs and admins): platform console and device installation.
const STAFF_ROUTES = { '/': Overview, '/clients': Clients, '/clients/contact': Contact, '/devices': Devices, '/install': EnrollDevice }
const FM_ROUTES = {
  '/admin/install': InstallRedirect,
  '/admin': Dashboard, '/admin/spaces': Spaces, '/admin/devices': Devices, '/admin/settings': Settings, '/admin/profile': Profile,
}

// GET /me failure -> what to show. A 401 that survives one reload means the gateway does not pass the token.
const FAILURE = { 0: 'offline', 401: 'unauthenticated', 403: 'forbidden' }
const RELOADED = 'optispace.reloaded-on-401'
const BOOTED = 'optispace.booted'
const BOOT_MS = 1500

// True once per browser session; storage blocked means no boot hold rather than one on every load.
const FIRST_BOOT = (() => {
  try {
    if (sessionStorage.getItem(BOOTED)) return false
    sessionStorage.setItem(BOOTED, '1')
    return true
  } catch {
    return false
  }
})()

// Keycloak signs users in before the app loads, so a reload is the whole login. The flag is cleared only by a
// successful /me: parallel 401s (StrictMode runs effects twice) must not reload again.
function reloadOnce() {
  try {
    if (sessionStorage.getItem(RELOADED)) return false
    sessionStorage.setItem(RELOADED, '1')
  } catch {
    return false
  }
  location.reload()
  return true
}

function forgetReload() {
  try { sessionStorage.removeItem(RELOADED) } catch { /* storage blocked: nothing to forget */ }
}

export default function App() {
  const [me, setMe] = useState(null)
  const [failure, setFailure] = useState(null)
  const [booting, setBooting] = useState(FIRST_BOOT)
  const { path, url, query } = useRoute()

  useEffect(() => {
    const expired = () => setFailure((f) => f ?? 'session')
    window.addEventListener('api:unauthorized', expired)
    const boot = setTimeout(() => setBooting(false), BOOT_MS)
    api.get('/me').then((m) => { forgetReload(); configureTiming(m.demo_timing); setMe(m) }, (e) => {
      if (e.status === 401 && reloadOnce()) return
      setFailure(e.code === 'NO_ORGANIZATION' ? 'noOrganization' : FAILURE[e.status] ?? 'server')
    })
    return () => { clearTimeout(boot); window.removeEventListener('api:unauthorized', expired) }
  }, [])

  if (failure) return <ErrorPage kind={failure} standalone />
  if (!me || booting) return <Loader full label="Chargement de vos espaces" />

  const fm = me.role === 'facility_manager'
  const device = ['/admin/install', '/admin/spaces'].includes(path) ? query.get('device') : null
  if (device && me.role === 'staff') return <Redirect to={'/devices?id=' + encodeURIComponent(device)} />
  if (device && me.role === 'employee') {
    return <Shell me={me}><p className="note">Cette étiquette sert à l’installation. Pour réserver cette salle, ouvrez <Link to="/">Réserver</Link>.</p><Toaster /></Shell>
  }
  const Page = me.role === 'staff' ? STAFF_ROUTES[path] : ROUTES[path] ?? (fm ? FM_ROUTES[path] : undefined)
  return (
    <Shell me={me}>
      {Page
        ? <Page key={url} me={me} setMe={setMe} />
        : <ErrorPage kind={path.startsWith('/admin') && me.role === 'employee' ? 'forbidden' : 'notFound'} />}
      <Toaster />
    </Shell>
  )
}
