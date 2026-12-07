import type { Tile } from './rpgMap'

// The kitchen background is 1536 × 1024. A tile is 32 pixels in the source art.
const cellSize = 32
const columns = 48
const rows = 32
type Rect = readonly [left: number, top: number, right: number, bottom: number]

function tileAt(x: number, y: number): Tile {
  return { x: Math.floor(x / cellSize), y: Math.floor(y / cellSize) }
}

function floorFromPainting(paths: Rect[], furniture: Rect[]) {
  function contains(x: number, y: number, rect: Rect) {
    return x >= rect[0] && y >= rect[1] && x < rect[2] && y < rect[3]
  }
  return Array.from({ length: rows }, (_, row) =>
    Array.from({ length: columns }, (_, column) => {
      const x = (column + 0.5) * cellSize
      const y = (row + 0.5) * cellSize
      return paths.some(rect => contains(x, y, rect)) && !furniture.some(rect => contains(x, y, rect)) ? '.' : '#'
    }).join(''),
  )
}

export const kitchenFurniture = {
  fruitAndVegShelf: [46, 397, 180, 631],
  washStation: [78, 750, 255, 900],
  serviceCounter: [322, 807, 592, 918],
  guestTable: [854, 807, 1114, 920],
  criticTable: [1200, 807, 1440, 920],
} as const satisfies Record<string, Rect>

const [, rackTop, rackFront, rackBottom] = kitchenFurniture.fruitAndVegShelf
const rackFrontColumn = Math.ceil(rackFront / cellSize - 0.5)
const rackFirstRow = Math.ceil(rackTop / cellSize - 0.5)
const rackEndRow = Math.ceil(rackBottom / cellSize - 0.5)
const rackInteractionTiles = Array.from({ length: rackEndRow - rackFirstRow }, (_, row) => ({
  x: rackFrontColumn,
  y: rackFirstRow + row,
}))

export const kitchenWaiter = {
  home: tileAt(432, 784),
  pickup: tileAt(944, 400),
  tastingTable: tileAt(1168, 816),
}

export const kitchenMap = {
  art: 'fridge-wars/map-kitchen',
  start: tileAt(768, 879),
  floor: floorFromPainting([
    [46, 322, 1490, 922],
  ], [
    [448, 421, 1088, 674], // Prep island
    ...Object.values(kitchenFurniture),
    [854, 740, 1114, 807], [1200, 740, 1440, 807], // Dining chairs and seated guests
    [680, 322, 738, 360], [889, 322, 953, 368], [1104, 322, 1167, 360], // Crew along the back counter
  ]),
  stations: [
    { id: 'fridge', ...tileAt(144, 304), label: 'Fridge', fixture: [96, 85, 228, 321], example: 'yogurt' },
    { id: 'produce', ...tileAt(192, 530), label: 'Fruit & Veg', fixture: kitchenFurniture.fruitAndVegShelf, interactFrom: rackInteractionTiles, example: 'lemon' },
    { id: 'pantry', ...tileAt(1294, 304), label: 'Dry Pantry', fixture: [1136, 81, 1490, 310], example: 'rice' },
    { id: 'leftovers', ...tileAt(1026, 652), label: 'Prepared Dishes', fixture: [870, 550, 1088, 674], example: 'leftover pizza' },
  ] as const,
  stove: { id: 'stove', ...tileAt(784, 304), label: 'Stove', fixture: [657, 157, 878, 319] as const, action: 'Open cooking options' },
}

export type KitchenStation = typeof kitchenMap.stations[number]
