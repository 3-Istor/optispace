// npm test: money format and the fixed client colours of the staff charts.
import assert from 'node:assert/strict'
import { colorOf, dayDiff, eur, eurUnit, foldMonthly, fr1, hours, niceTop, timeline } from './series.js'

assert.equal(eur(241800).replace(/\s/g, ' '), '2 418 €')
assert.equal(eurUnit(3950).replace(/\s/g, ' '), '39,50 €')
assert.deepEqual([0, 4, 5, 6, 10, 11, 20, 21, 51, 101].map(niceTop), [4, 4, 5, 10, 10, 20, 20, 50, 100, 200])
assert.equal(fr1(1.25), '1,3')
assert.equal(fr1(0), '0,0')
assert.equal(hours(8880), '148 h')
assert.equal(dayDiff('2026-12-06', '2027-01-15'), 40)
assert.equal(dayDiff('2026-03-28', '2026-03-29'), 1)

const co = (organization, v) => ({ organization, name: organization.toUpperCase(), mrr_by_month: Array(12).fill(v) })
const companies = ['g', 'a', 'f', 'b', 'e', 'c', 'd'].map((o, i) => co(o, i + 1))
const colors = colorOf(companies)
assert.deepEqual(['a', 'b', 'c', 'd', 'e'].map((o) => colors.get(o).color), ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac'])
assert.deepEqual(colors.get('f'), { color: '#8A94A3', label: 'Autres' })
assert.deepEqual(colors.get('g'), { color: '#8A94A3', label: 'Autres' })

const folded = foldMonthly(companies, colors)
assert.equal(folded.length, 6)
assert.deepEqual(folded.at(-1).values, Array(12).fill(3 + 1)) // f=3, g=1
assert.equal(folded.at(-1).label, 'Autres')
assert.equal(folded[0].label, 'A')

const tl = timeline([{ organization: 'a', name: 'A', signed_on: '2026-01-15', renewal_on: '2027-01-15', price_locked_until: '2027-12-31' }, { organization: 'b', name: 'B', signed_on: null }], colors, '2026-07-01')
assert.equal(tl.rows.length, 1)
assert.equal(tl.from, '2026-01-01')
assert.equal(tl.to, '2027-12-31')
assert.ok(tl.todayIndex > 0.24 && tl.todayIndex < 0.26 && tl.rows[0].lock === 1)
