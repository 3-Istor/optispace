const normalize = (text) => String(text).normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()
export function roomValue(room, metric) {
  if (metric === 'occupancy_pct' && !room.reliable) return null
  return room.current[metric] ?? null
}

export function compareRooms(rooms, { search = '', equipment = '', capacity = '', sort = 'reserved_initial_min', ascending = false } = {}) {
  const needle = normalize(search.trim())
  return rooms.filter((room) => (!needle || normalize(room.name).includes(needle))
    && (!equipment || room.equipment.includes(equipment)) && (!capacity || room.capacity >= Number(capacity)))
    .sort((a, b) => {
      const tie = a.name.localeCompare(b.name, 'fr')
      if (sort === 'name') return (ascending ? 1 : -1) * tie
      const left = roomValue(a, sort), right = roomValue(b, sort)
      if (left == null || right == null) return left == null ? (right == null ? tie : 1) : -1
      return (ascending ? left - right : right - left) || tie
    })
}

export function leaders(rooms, metric, ascending = false) {
  const eligible = rooms.filter((room) => roomValue(room, metric) != null)
  if (!eligible.length || (metric === 'reserved_initial_min' && !eligible.some((room) => roomValue(room, metric) > 0))) return []
  const ordered = compareRooms(eligible, { sort: metric, ascending })
  return ordered.filter((room) => roomValue(room, metric) === roomValue(ordered[0], metric))
}
