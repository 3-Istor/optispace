// npm test: Europe/Paris <-> UTC conversions and 5-minute slots.
import assert from 'node:assert/strict'
import { BUSY_WINDOW, configureTiming, busySpans, ceilTime, fmtDelta, fmtDuration, fmtPeriod, fmtTime, freeRanges, freeUntil, fromParis, inWindow, nextFree, nextSlot, overlapping, pickStart, presenceSpans, toParis } from './time.js'

assert.equal(fromParis('2026-11-03', '14:10').toISOString(), '2026-11-03T13:10:00.000Z') // winter, UTC+1
assert.equal(fromParis('2026-07-01', '14:10').toISOString(), '2026-07-01T12:10:00.000Z') // summer, UTC+2
assert.deepEqual(toParis(new Date('2026-11-02T23:30:00Z')), { date: '2026-11-03', time: '00:30' })
assert.equal(fmtTime('2026-11-03T13:10:00Z'), '14:10')
assert.equal(ceilTime('14:03'), '14:05')
assert.equal(ceilTime('14:05'), '14:05')
assert.equal(ceilTime('23:58'), '23:55')
assert.equal(nextSlot(new Date('2026-11-03T13:10:00Z')).toISOString(), '2026-11-03T13:10:00.000Z')
assert.equal(nextSlot(new Date('2026-11-03T13:10:01Z')).toISOString(), '2026-11-03T13:15:00.000Z')
assert.deepEqual([45, 60, 65, 90].map(fmtDuration), ['45 min', '1 h', '1 h 05', '1 h 30'])
assert.deepEqual([190, -120, 0].map((d) => fmtDelta(d)), ['▲ +3 h 10', '▼ −2 h', ''])
assert.equal(fmtDelta(-4, (v) => `${v} pts`), '▼ −4 pts')
// Assistant source periods: exclusive end, Paris days (23:00Z is Paris midnight in winter), cut at now.
assert.equal(fmtPeriod({ from: '2026-10-31T23:00:00Z', to: '2026-11-30T23:00:00Z' }), 'du 1er au 30 nov.')
assert.equal(fmtPeriod({ from: '2026-10-27T23:00:00Z', to: '2026-11-03T14:20:00Z' }), 'du 28 oct. au 3 nov.')
assert.equal(fmtPeriod({ from: '2026-12-02T23:00:00Z', to: '2026-12-03T23:00:00Z' }), 'du 3 déc.')
const at = (s, presence) => ({ observed_at: `2026-11-03T10:00:${String(s).padStart(2, '0')}Z`, presence })
const t0 = Date.parse('2026-11-03T10:00:00Z')
// Unsorted input; an absent sample cuts the span; the last sample lasts 30 s.
assert.deepEqual(presenceSpans([at(20, 'absent'), at(0, 'present'), at(10, 'present'), at(50, 'present')]),
  [[t0, t0 + 20000], [t0 + 50000, t0 + 80000]])
// Day strip: 10:00-11:00, 11:00-12:00 released at 11:20, a cancelled one, 14:00-15:00 (UTC here).
const h = (hhmm) => Date.parse(`2026-11-03T${hhmm}:00Z`)
const res = (start, end, extra) => ({ start_at: new Date(h(start)).toISOString(), end_at: new Date(h(end)).toISOString(), status: 'active', released_at: null, ...extra })
const spans = busySpans([
  res('14:00', '15:00'), res('10:00', '11:00'), res('12:00', '13:00', { status: 'cancelled' }),
  res('11:00', '12:00', { status: 'released', released_at: new Date(h('11:20')).toISOString() }),
])
assert.deepEqual(spans, [[h('10:00'), h('11:20')], [h('14:00'), h('15:00')]]) // sorted, touching spans merged, release ends early
assert.equal(freeUntil(spans, h('12:00')), h('14:00'))
assert.equal(freeUntil(spans, h('15:00')), null) // nothing after: free for the rest of the day
const HOUR = 3600000
assert.equal(nextFree(spans, h('10:30'), HOUR, h('23:00')), h('11:20')) // right after the release
assert.equal(nextFree(spans, h('10:30'), 3 * HOUR, h('23:00')), h('15:00')) // the 11:20-14:00 gap is too short
assert.equal(nextFree(spans, h('13:30'), HOUR, h('23:00')), h('15:00'))
assert.equal(nextFree([[h('10:00'), h('11:22')]], h('10:30'), HOUR, h('23:00')), h('11:25')) // starts on a 5-minute boundary
assert.equal(nextFree(spans, h('14:30'), HOUR, h('15:30')), null) // would end after the known day

// Free ranges of a day window around spans (10:00-11:20, 14:00-15:00), for a duration.
assert.deepEqual(freeRanges(spans, h('08:00'), h('19:00'), HOUR), [[h('08:00'), h('10:00')], [h('11:20'), h('14:00')], [h('15:00'), h('19:00')]])
assert.deepEqual(freeRanges(spans, h('08:00'), h('19:00'), 3 * HOUR), [[h('15:00'), h('19:00')]]) // gaps too short are left out
assert.deepEqual(freeRanges([[h('10:00'), h('11:22')]], h('10:30'), h('13:00'), HOUR), [[h('11:25'), h('13:00')]]) // 5-minute starts, window starts mid-span
assert.deepEqual(freeRanges(spans, h('08:02'), h('09:00'), 0), [[h('08:05'), h('09:00')]]) // "now" rounds up to the next slot
assert.deepEqual(freeRanges([[h('07:00'), h('20:00')]], h('08:00'), h('19:00'), 0), []) // taken all day
// Click on the strip: the start under the pointer, pulled back so the duration fits before the next span.
const ranges = freeRanges(spans, h('08:00'), h('19:00'), HOUR)
assert.equal(pickStart(ranges, h('08:47'), HOUR), h('08:45'))
assert.equal(pickStart(ranges, h('09:40'), HOUR), h('09:00')) // 09:40 + 1 h would hit 10:00
assert.equal(pickStart(ranges, h('13:58'), 25 * 60000), h('13:35')) // pulled back to a 5-minute boundary
assert.equal(pickStart(ranges, h('10:30'), HOUR), null) // on a taken span
// Week of the user's busy spans: days 1 to 8 are inside; the ninth and the day before need a refetch.
const d0 = +fromParis('2026-12-07', '00:00')
assert.equal(inWindow(d0, d0), true)
assert.equal(inWindow(d0, d0 + 7 * 864e5), true)
assert.equal(inWindow(d0, d0 + BUSY_WINDOW), false)
assert.equal(inWindow(d0, d0 - 864e5), false)
assert.equal(inWindow(NaN, d0), false) // nothing fetched yet
// Slot against busy spans: half-open, so touching ends do not overlap; the first overlapping span wins.
assert.equal(overlapping(spans, h('11:20'), h('14:00')), undefined)
assert.deepEqual(overlapping(spans, h('11:00'), h('14:30')), [h('10:00'), h('11:20')])
assert.deepEqual(overlapping(spans, h('14:15'), h('14:45')), [h('14:00'), h('15:00')])
console.log('time.js ok')

configureTiming(true) // demo mode: 1-minute grid
assert.equal(ceilTime('14:03'), '14:03')
assert.equal(nextSlot(new Date('2026-11-03T13:10:01Z')).toISOString(), '2026-11-03T13:11:00.000Z')
configureTiming(false)
