<script setup lang="ts">
import type { MapSpot, Tile } from '~/utils/rpgMap'
import type { ArcadeSound } from '~/utils/arcadeSoundEffects'
import { routeThroughTiles, tilePercent, WALK_TILE_MS } from '~/utils/rpgMap'

const props = defineProps<{
  title: string
  floor: readonly string[]
  start: Tile
  spots: MapSpot[]
  background?: string
  instructions?: string
  disabled?: boolean
  footstep?: ArcadeSound
}>()
const { play } = useArcadeSound()
const emit = defineEmits<{ interact: [id: string]; shortcut: [key: 'n' | 'i'] }>()
const slots = defineSlots<{
  player?(props: { walking: boolean; facingLeft: boolean }): unknown
  scenery?(): unknown
  toolbar?(): unknown
}>()
const position = ref<Tile>({ ...props.start })
const stride = ref(false)
const facingLeft = ref(false)
const walking = shallowRef(false)
const board = ref<HTMLElement>()
defineExpose({ focus: () => board.value?.focus({ preventScroll: true }) })
let walkVersion = 0
let settleTimer: ReturnType<typeof setTimeout> | undefined
let keyTimer: ReturnType<typeof setTimeout> | undefined
let nextStepAt = 0
const heldDirections = new Map<string, Tile>()

const columns = computed(() => props.floor[0]?.length ?? 1)
const tiles = computed(() => props.floor.flatMap((row, y) => Array.from(row, (terrain, x) => ({ x, y, terrain }))))
const distance = (a: Tile, b: Tile) => Math.abs(a.x - b.x) + Math.abs(a.y - b.y)
function canReachSpot(spot: MapSpot) {
  return spot.interactFrom
    ? spot.interactFrom.some(tile => distance(tile, position.value) === 0)
    : distance(spot, position.value) <= (props.background ? 1 : 0)
}
const nearbySpot = computed(() => {
  const nearby = props.spots.filter(canReachSpot)
  return nearby.find(spot => distance(spot, position.value) === 0) ?? nearby.find(spot => !spot.done) ?? nearby[0]
})
const directions: Record<string, Tile> = {
  arrowleft: { x: -1, y: 0 }, a: { x: -1, y: 0 },
  arrowright: { x: 1, y: 0 }, d: { x: 1, y: 0 },
  arrowup: { x: 0, y: -1 }, w: { x: 0, y: -1 },
  arrowdown: { x: 0, y: 1 }, s: { x: 0, y: 1 },
}

onMounted(() => window.addEventListener('blur', releaseDirections))
onBeforeUnmount(() => {
  walkVersion++
  window.removeEventListener('blur', releaseDirections)
  releaseDirections()
  clearTimeout(settleTimer)
})

function percent(tile: Tile) {
  return tilePercent(tile, columns.value, props.floor.length)
}

function stepTo(next: Tile) {
  const terrain = props.floor[next.y]?.[next.x]
  if (!terrain || terrain === '#') return
  if (next.x !== position.value.x) facingLeft.value = next.x < position.value.x
  position.value = next
  if (props.footstep) void play(props.footstep)
  nextStepAt = performance.now() + WALK_TILE_MS
  stride.value = !stride.value
  if (slots.player) {
    walking.value = true
    clearTimeout(settleTimer)
    settleTimer = setTimeout(() => { walking.value = false }, WALK_TILE_MS + 45)
  }
  const doorway = props.spots.find(spot => spot.enterOnStep && distance(spot, next) === 0)
  if (doorway && !props.disabled) {
    releaseDirections()
    interact(doorway)
  }
}

function stepBy(direction: Tile) {
  walkVersion++
  if (performance.now() < nextStepAt) return
  stepTo({ x: position.value.x + direction.x, y: position.value.y + direction.y })
}

function releaseDirections() {
  heldDirections.clear()
  clearTimeout(keyTimer)
  keyTimer = undefined
}

function repeatDirection() {
  const direction = [...heldDirections.values()].at(-1)
  if (!direction) return
  stepBy(direction)
  const remaining = nextStepAt - performance.now()
  keyTimer = setTimeout(repeatDirection, remaining > 0 ? Math.ceil(remaining) : WALK_TILE_MS)
}

function routeToSpot(spot: MapSpot) {
  if (spot.enterOnStep) return routeThroughTiles(props.floor, position.value, spot)
  if (canReachSpot(spot)) return []
  if (!props.background) return routeThroughTiles(props.floor, position.value, spot)
  const approaches = spot.interactFrom ?? [
    spot,
    { x: spot.x, y: spot.y + 1 },
    { x: spot.x + 1, y: spot.y },
    { x: spot.x - 1, y: spot.y },
    { x: spot.x, y: spot.y - 1 },
  ]
  const routes = approaches.map(tile => routeThroughTiles(props.floor, position.value, tile)).filter(path => path.length)
  return routes.sort((a, b) => a.length - b.length)[0] ?? []
}

async function walkTo(target: Tile, spot?: MapSpot) {
  releaseDirections()
  const version = ++walkVersion
  const path = spot ? routeToSpot(spot) : routeThroughTiles(props.floor, position.value, target)
  board.value?.focus({ preventScroll: true })
  for (const tile of path) {
    const remaining = nextStepAt - performance.now()
    if (remaining > 0) await new Promise(resolve => setTimeout(resolve, Math.ceil(remaining)))
    if (version !== walkVersion) return
    stepTo(tile)
  }
  if (spot?.interactFrom && path.length) {
    const remaining = nextStepAt - performance.now()
    if (remaining > 0) await new Promise(resolve => setTimeout(resolve, Math.ceil(remaining)))
  }
  if (version === walkVersion && spot?.interactFrom && canReachSpot(spot)) interact(spot)
  if (version === walkVersion && spot?.enterOnStep && distance(spot, position.value) === 0) interact(spot)
}

function onTileClick(event: MouseEvent) {
  const bounds = board.value?.getBoundingClientRect()
  if (!bounds) return
  void walkTo({
    x: Math.floor((event.clientX - bounds.left) / bounds.width * columns.value),
    y: Math.floor((event.clientY - bounds.top) / bounds.height * props.floor.length),
  })
}

function interact(spot = nearbySpot.value) {
  if (spot && !spot.done && !props.disabled) {
    walkVersion++
    emit('interact', spot.id)
  }
}

function onMapKey(event: KeyboardEvent) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.target !== board.value) return
  const key = event.key.toLowerCase()
  const direction = directions[key]
  if (direction) {
    event.preventDefault()
    if (event.repeat || heldDirections.has(key)) return
    heldDirections.set(key, direction)
    walkVersion++
    if (!keyTimer) repeatDirection()
  } else if (key === 'e' || key === 'enter') {
    event.preventDefault()
    if (!event.repeat) interact()
  } else if (!event.repeat && (key === 'n' || key === 'i')) {
    emit('shortcut', key)
  }
}

function onMapKeyUp(event: KeyboardEvent) {
  heldDirections.delete(event.key.toLowerCase())
  if (!heldDirections.size) releaseDirections()
}
</script>

<template>
  <section class="rpg-map">
    <div v-if="slots.toolbar" class="rpg-map-heading">
      <h2>{{ title }}</h2>
      <slot name="toolbar" />
    </div>
    <h2 v-else>{{ title }}</h2>
    <p class="muted rpg-instructions">{{ instructions ?? 'Focus the map, walk with WASD or the arrow keys, and press E when an action appears.' }}</p>
    <div class="rpg-playfield">
    <div ref="board" class="rpg-board" :class="{ 'rpg-painted-board': background }" role="group" tabindex="0" :aria-label="title + ' map'"
      :style="{ '--map-columns': columns, '--map-rows': floor.length, '--walk-tile-time': `${WALK_TILE_MS}ms` }"
      @keydown="onMapKey" @keyup="onMapKeyUp" @blur="releaseDirections" @click="onTileClick">
      <img v-if="background" class="rpg-map-art" :src="arcadeArt(background)" alt="" />
      <div v-else class="rpg-tiles" aria-hidden="true">
        <span v-for="tile in tiles" :key="`${tile.x},${tile.y}`" :class="tile.terrain === '#' ? 'rpg-wall' : { 'rpg-tile-alt': (tile.x + tile.y) % 2 }" />
      </div>
      <slot name="scenery" />
      <button v-for="spot in spots" :key="spot.id" type="button" class="rpg-spot"
        :class="{ 'rpg-spot-done': spot.done, 'rpg-spot-near': nearbySpot?.id === spot.id, 'rpg-spot-label-above': spot.labelAbove, 'rpg-spot-fixture': spot.markerArea, 'rpg-spot-door': spot.enterOnStep }"
        :data-spot="spot.id"
        :style="spot.markerArea ?? percent(spot)"
        :aria-label="spot.enterOnStep ? spot.action : (spot.interactFrom ? 'Visit ' : 'Walk to ') + spot.label"
        @click.stop="walkTo(spot, spot)">
        <img v-if="spot.art" :src="arcadeArt(spot.art)" alt="" />
        <span>{{ spot.label }}<span v-if="spot.done" aria-hidden="true"> ✓</span></span>
      </button>
      <div class="rpg-player" :style="percent(position)">
        <slot name="player" :walking="walking" :facingLeft="facingLeft">
          <PixelWalker :stride="stride" :facing-left="facingLeft" />
        </slot>
      </div>
    </div>
    </div>
    <div class="rpg-controls">
      <div class="rpg-dpad" aria-label="Movement controls" role="group">
        <button class="btn btn-secondary" type="button" aria-label="Move left" @click="stepBy(directions.arrowleft!)">←</button>
        <button class="btn btn-secondary" type="button" aria-label="Move up" @click="stepBy(directions.arrowup!)">↑</button>
        <button class="btn btn-secondary" type="button" aria-label="Move down" @click="stepBy(directions.arrowdown!)">↓</button>
        <button class="btn btn-secondary" type="button" aria-label="Move right" @click="stepBy(directions.arrowright!)">→</button>
      </div>
      <button type="button" class="btn" :disabled="!nearbySpot || nearbySpot.done || disabled" @click="interact()">
        {{ nearbySpot?.done ? 'Already collected' : nearbySpot?.action ?? 'Walk to a target' }}
      </button>
    </div>
    <p class="rpg-location scene-label" role="status">{{ nearbySpot && !nearbySpot.done ? `E · ${nearbySpot.action}` : nearbySpot?.label ?? 'Exploring' }}</p>
  </section>
</template>

<style scoped>
.rpg-map-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.25rem 0.5rem;
}
</style>
