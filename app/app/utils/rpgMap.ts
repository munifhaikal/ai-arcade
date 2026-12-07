export interface Tile {
  x: number
  y: number
}

export const WALK_TILE_MS = 120

export function tilePercent({ x, y }: Tile, columns: number, rows: number) {
  return { left: `${(x + 0.5) * 100 / columns}%`, top: `${(y + 0.5) * 100 / rows}%` }
}

export interface MapSpot extends Tile {
  id: string
  label: string
  art?: string
  action: string
  markerArea?: { left: string; top: string; width: string; height: string }
  interactFrom?: readonly Tile[]
  enterOnStep?: boolean
  labelAbove?: boolean
  done?: boolean
}

const adjacent = [[1, 0], [-1, 0], [0, 1], [0, -1]] as const
const tileKey = ({ x, y }: Tile) => `${x},${y}`

export function routeThroughTiles(floor: readonly string[], from: Tile, to: Tile): Tile[] {
  if (!floor[to.y]?.[to.x] || floor[to.y]?.[to.x] === '#') return []

  const queue = [{ tile: from, path: [] as Tile[] }]
  const visited = new Set([tileKey(from)])
  for (const { tile, path } of queue) {
    if (tile.x === to.x && tile.y === to.y) return path
    for (const [dx, dy] of adjacent) {
      const next = { x: tile.x + dx, y: tile.y + dy }
      const terrain = floor[next.y]?.[next.x]
      const key = tileKey(next)
      if (!terrain || terrain === '#' || visited.has(key)) continue
      visited.add(key)
      queue.push({ tile: next, path: [...path, next] })
    }
  }
  return []
}
