// Pure helpers of the staff charts: money, hours and the fixed client colours.
const EUR = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 })
export const eur = (cents) => `${EUR.format(cents / 100)} €`
// Unit prices keep their cents (39,50 €); totals stay whole euros.
const EUR_UNIT = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const eurUnit = (cents) => `${EUR_UNIT.format(cents / 100)} €`
// Top tick of a count axis: smallest of 4, 6, 10, 20, 50, 100, 200... that is >= max.
export function niceTop(max) {
  for (const n of [4, 6]) if (max <= n) return n
  for (let p = 10; ; p *= 10) for (const m of [1, 2, 5]) if (max <= m * p) return m * p
}
const ONE = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
export const fr1 = (n) => ONE.format(n)
export const hours = (min) => `${Math.round(min / 60)} h`

const DAY = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
export const dayOf = (iso) => DAY.format(new Date(`${iso}T00:00:00Z`))

export const DEVICE_COLORS = { in_service: '#1E56D6', offline: '#8A94A3', sealed: '#D5DCE6' }

const PALETTE = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac']
const OTHERS = { color: '#8A94A3', label: 'Autres' }

// The first five aliases (ascending) get a palette colour in order, so a client keeps its colour as others come and go.
export function colorOf(companies) {
  const sorted = [...companies].sort((a, b) => (a.organization < b.organization ? -1 : a.organization > b.organization ? 1 : 0))
  return new Map(sorted.map((c, i) => [c.organization, i < PALETTE.length ? { color: PALETTE[i], label: c.name } : OTHERS]))
}

// One series per coloured client, then « Autres » summed; client keys are the aliases.
export function foldMonthly(companies, colorMap) {
  const out = []
  let others = null
  for (const c of [...companies].sort((a, b) => (a.organization < b.organization ? -1 : 1))) {
    const { color, label } = colorMap.get(c.organization)
    if (color === OTHERS.color) {
      others ??= { key: 'others', label, color, values: Array(12).fill(0) }
      c.mrr_by_month.forEach((v, i) => { others.values[i] += v })
    } else out.push({ key: c.organization, label, color, values: [...c.mrr_by_month] })
  }
  return others ? [...out, others] : out
}

const day = (s) => Date.parse(`${s}T00:00:00Z`)
// Whole days from one ISO date ("2026-12-06") to another, both Paris calendar days.
export const dayDiff = (from, to) => Math.round((day(to) - day(from)) / 864e5)
const addYear = (s) => `${+s.slice(0, 4) + 1}${s.slice(4)}`

// Rows with positions in 0..1 on an axis from the first signed month to the last deadline (or today + 1 year).
// Companies without a signed_on are left out.
export function timeline(companies, colorMap, today) {
  const rows = companies.filter((c) => c.signed_on)
  if (!rows.length) return { rows: [], todayIndex: 0, from: today, to: today }
  const from = `${rows.map((c) => c.signed_on).sort()[0].slice(0, 7)}-01`
  const to = [addYear(today), ...rows.flatMap((c) => [c.renewal_on, c.price_locked_until])].filter(Boolean).sort().at(-1)
  const at = (s) => (s ? Math.min(1, Math.max(0, (day(s) - day(from)) / (day(to) - day(from)))) : null)
  return {
    from, to, todayIndex: at(today),
    rows: rows.map((c) => ({
      key: c.organization, label: c.name, color: colorMap.get(c.organization).color,
      start: at(c.signed_on), renewal: at(c.renewal_on), lock: at(c.price_locked_until),
      since: c.signed_on, renewalOn: c.renewal_on, lockOn: c.price_locked_until,
    })),
  }
}
