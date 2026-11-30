import assert from 'node:assert/strict'
import { compareRooms, leaders } from './roomComparison.js'

const room = (id, name, reliable, occupancy, booked, capacity = 6, equipment = []) => ({
  id, name, reliable, capacity, equipment, current: { occupancy_pct: occupancy, reserved_initial_min: booked, coverage_pct: reliable ? 100 : 10 },
})
const rooms = [room('a', 'Érable', true, 80, 120, 10, ['Écran']), room('b', 'Atelier', true, 20, 240),
  room('c', 'Sans mesures', false, 0, 360), room('d', 'Azur', true, 80, 120, 8, ['Écran'])]
assert.deepEqual(compareRooms(rooms, { sort: 'occupancy_pct', ascending: true }).map((r) => r.id), ['b', 'd', 'a', 'c'])
assert.deepEqual(leaders(rooms, 'occupancy_pct').map((r) => r.id), ['d', 'a'])
assert.deepEqual(leaders(rooms, 'reserved_initial_min').map((r) => r.id), ['c'])
assert.deepEqual(compareRooms(rooms, { search: 'erable', equipment: 'Écran', capacity: 9 }).map((r) => r.id), ['a'])
assert.deepEqual(leaders([room('a', 'Empty', false, null, 0)], 'reserved_initial_min'), [])
assert.deepEqual(leaders([room('a', 'Empty', false, 0, 0)], 'occupancy_pct'), [])
assert.deepEqual(rooms.map((r) => r.id), ['a', 'b', 'c', 'd'])
console.log('Room comparisons: missing measures, ties, booking demand and inventory filters OK')
