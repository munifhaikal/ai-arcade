<script setup lang="ts">
import type { KitchenStation } from '~/utils/arcadeMaps'
import { kitchenFurniture, kitchenWaiter } from '~/utils/arcadeMaps'
import type { Tile } from '~/utils/rpgMap'
import { routeThroughTiles, tilePercent, WALK_TILE_MS } from '~/utils/rpgMap'

const props = defineProps<{ disabled: boolean; activeCrew?: string; deliveryRequest: number; heating: boolean }>()
const emit = defineEmits<{ collect: [station: KitchenStation]; cook: []; deliveryFinished: [request: number] }>()
const waiterPosition = shallowRef<Tile>(kitchenWaiter.home)
const waiterWorking = shallowRef(false)
const waiterWalking = shallowRef(false)
const waiterFacingLeft = shallowRef(false)
const waiterCarrying = shallowRef(false)
const mapRows = kitchenMap.floor.length
const mapColumns = kitchenMap.floor[0]!.length
let deliveredRequest = 0
let unmounted = false
onBeforeUnmount(() => { unmounted = true })

const spots = [
  ...kitchenMap.stations.map(station => ({ ...station, action: `Visit ${station.label}` })),
  kitchenMap.stove,
].map(spot => ({ ...spot, markerArea: furnitureStyle(spot.fixture) }))
const crew = [
  { id: 'inspector', label: 'Pantry Inspector', x: 1134, y: 353 },
  { id: 'chef', label: 'Chef', x: 691, y: 353 },
  { id: 'nutritionist', label: 'Nutritionist', x: 925, y: 351 },
  { id: 'waiter', label: 'Waiter', x: 423, y: 812 },
  { id: 'critic', label: 'Critic', x: 1316, y: 857 },
]
const shelfRows = [
  ['lemon', 'tomato'],
  ['spinach', 'carrot'],
  ['garlic', 'lemon'],
]

const wait = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms))

function skipDeliveryMotion() {
  return unmounted || window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

async function walkWaiter(target: Tile) {
  const path = routeThroughTiles(kitchenMap.floor, waiterPosition.value, target)
  if (!path.length) return
  waiterWalking.value = true
  for (const tile of path) {
    if (skipDeliveryMotion()) break
    if (tile.x !== waiterPosition.value.x) waiterFacingLeft.value = tile.x < waiterPosition.value.x
    waiterPosition.value = tile
    await wait(WALK_TILE_MS)
  }
  waiterWalking.value = false
}

watch(() => props.deliveryRequest, async () => {
  if (waiterWorking.value) return
  waiterWorking.value = true
  try {
    while (!unmounted && deliveredRequest < props.deliveryRequest) {
      const request = props.deliveryRequest
      if (!skipDeliveryMotion()) {
        await walkWaiter(kitchenWaiter.pickup)
        if (!skipDeliveryMotion()) {
          waiterCarrying.value = true
          await wait(WALK_TILE_MS * 3)
          await walkWaiter(kitchenWaiter.tastingTable)
        }
      }
      waiterCarrying.value = false
      if (!skipDeliveryMotion()) await wait(WALK_TILE_MS * 2)
      if (request === props.deliveryRequest && !skipDeliveryMotion()) {
        await walkWaiter(kitchenWaiter.home)
      }
      deliveredRequest = request
    }
  } finally {
    waiterPosition.value = kitchenWaiter.home
    waiterFacingLeft.value = false
    waiterWorking.value = false
  }
  if (!unmounted) emit('deliveryFinished', deliveredRequest)
})

function furnitureStyle([left, top, right, bottom]: readonly [number, number, number, number]) {
  return {
    left: `${left / 1536 * 100}%`,
    top: `${top / 1024 * 100}%`,
    width: `${(right - left) / 1536 * 100}%`,
    height: `${(bottom - top) / 1024 * 100}%`,
  }
}

function handleInteract(id: string) {
  if (id === 'stove') emit('cook')
  else {
    const station = kitchenMap.stations.find(item => item.id === id)
    if (station) emit('collect', station)
  }
}
</script>

<template>
  <RpgMap class="kitchen-set" title="Explore the kitchen" :floor="kitchenMap.floor" :start="kitchenMap.start"
    instructions="Click a labeled station to walk there, or move with WASD or the arrow keys. When nearby, press E or use the action button."
    :spots="spots" :background="kitchenMap.art" :disabled="disabled" footstep="kitchenStep" @interact="handleInteract">
    <template #player="{ walking, facingLeft }">
      <ChefWalker :walking="walking" :facing-left="facingLeft" />
    </template>
    <template #scenery>
      <div class="kitchen-scenery" aria-hidden="true">
        <div class="critic-chair" />
        <div v-for="member in crew" :key="member.id" class="crew-station"
          :class="[
            `crew-${member.id}`,
            { 'crew-on-duty': activeCrew === member.id || (member.id === 'waiter' && waiterWorking),
              'crew-delivering': member.id === 'waiter' && waiterWorking },
          ]"
          :style="member.id === 'waiter'
            ? tilePercent(waiterPosition, mapColumns, mapRows)
            : { left: `${member.x / 1536 * 100}%`, top: `${member.y / 1024 * 100}%` }">
          <span :key="activeCrew === member.id ? 'working' : 'idle'" class="crew-sprite"
            :class="{ 'waiter-walking': member.id === 'waiter' && waiterWalking,
              'waiter-left': member.id === 'waiter' && waiterFacingLeft,
              'waiter-carrying': member.id === 'waiter' && waiterCarrying }"
            :style="{ backgroundImage: `url('/images/arcade/fridge-wars/crew/${member.id}.png')` }" />
          <span class="crew-name">{{ member.label }}</span>
        </div>
        <div class="fruit-veg-shelf" :style="furnitureStyle(kitchenFurniture.fruitAndVegShelf)">
          <div v-for="(row, rowIndex) in shelfRows" :key="rowIndex" class="fruit-veg-shelf-row">
            <img v-for="(item, itemIndex) in row" :key="itemIndex"
              :src="arcadeArt(`fridge-wars/ingredients/${item}`)" alt="" />
          </div>
        </div>
        <div class="wash-station" :style="furnitureStyle(kitchenFurniture.washStation)">
          <div class="dish-rack"><i /><i /><i /><b /><b /></div>
          <div class="dishwasher"><i /><b /></div>
        </div>
        <div class="service-counter" :style="furnitureStyle(kitchenFurniture.serviceCounter)">
          <div class="service-top"><i class="plate" /><i class="ticket-book" /><i class="cup" /></div>
          <div class="service-front"><i /><i /><i /></div>
        </div>
        <div class="dining-table guest-table" :style="furnitureStyle(kitchenFurniture.guestTable)">
          <div class="seated-guest guest-suit"><span class="diner-sprite" /></div>
          <div class="seated-guest guest-green"><span class="diner-sprite" /></div>
          <div class="table-cloth">
            <i class="plate guest-plate" /><i class="plate second-plate" />
            <i class="cup first-cup" /><i class="cup second-cup" />
          </div>
        </div>
        <div class="dining-table tasting-table" :style="furnitureStyle(kitchenFurniture.criticTable)">
          <div class="table-cloth">
            <i class="plate tasting-plate" /><i class="cup" /><i class="cutlery" />
          </div>
        </div>
      </div>
      <div v-if="heating" class="kitchen-heat" aria-hidden="true">
        <span class="kitchen-flame" />
        <span v-for="puff in 3" :key="puff" class="kitchen-steam" :style="{ '--puff': puff }" />
      </div>
    </template>
  </RpgMap>
</template>

<style scoped>
.kitchen-scenery {
  position: absolute;
  inset: 0;
  z-index: 1;
  pointer-events: none;
  container-type: inline-size;
  --wood-edge: #481f21;
  --wood: #91472d;
  --brass: #f1ae62;
}
.crew-station {
  position: absolute;
  width: 11%;
  transform: translate(-50%, -98%);
}
.crew-sprite {
  display: block;
  aspect-ratio: 1;
  background-size: 800% 100%;
  background-repeat: no-repeat;
  image-rendering: pixelated;
  filter: drop-shadow(0 2px #2b1522a8);
}
.crew-critic .crew-sprite {
  clip-path: inset(0 0 24%);
  transform: translateY(17%);
}
.crew-name {
  position: absolute;
  z-index: 2;
  left: 50%;
  top: 100%;
  transform: translateX(-50%);
  padding: 0.16em 0.38em;
  background: #341d23;
  border-bottom: 2px solid #a75f3e;
  color: #ffe5bd;
  white-space: nowrap;
  font: 700 clamp(0.38rem, 1.18cqw, 0.7rem) var(--display-face);
}
.crew-waiter .crew-name { top: 181%; }
.crew-delivering .crew-name { top: 96%; }
.crew-critic .crew-name { top: 141%; }
.waiter-left { scale: -1 1; }
.waiter-carrying::after {
  content: '';
  position: absolute;
  left: 55%;
  top: 42%;
  width: 16%;
  height: 6%;
  background: linear-gradient(#ae7947 50%, #e1d6b7 50%);
  box-shadow: 0 1px #392327;
}
.crew-on-duty .crew-name {
  background: #624124;
  border-color: #ffd38a;
  color: #fff3c6;
}
.crew-on-duty .crew-sprite {
  filter: drop-shadow(0 0 4px #ffbd65a0);
}
@media (prefers-reduced-motion: no-preference) {
  .crew-inspector { --crew-period: 2.55s; --crew-phase: -0.2s; }
  .crew-chef { --crew-period: 1.8s; --crew-phase: -0.85s; }
  .crew-nutritionist { --crew-period: 3.25s; --crew-phase: -1.7s; }
  .crew-waiter {
    transition: left var(--walk-tile-time) linear, top var(--walk-tile-time) linear;
  }
  .crew-critic { --crew-period: 3.7s; --crew-phase: -1s; }
  .crew-sprite {
    animation: kitchen-crew-loop var(--crew-period) steps(1, end) var(--crew-phase) infinite;
  }
  .crew-on-duty .crew-sprite {
    animation-duration: 985ms;
    animation-delay: 0s;
  }
  .crew-waiter .crew-sprite { animation: waiter-idle 2.15s steps(1, end) infinite; }
  .crew-waiter .waiter-walking { animation: waiter-walk calc(var(--walk-tile-time) * 4) steps(8, jump-none) infinite; }
}
@keyframes waiter-idle {
  0%, 100% { transform: none; }
  40% { transform: scaleY(0.975); transform-origin: center 97%; }
  70% { transform: none; }
}
@keyframes waiter-walk { from { background-position: 0% 0; } to { background-position: 100% 0; } }
@keyframes kitchen-crew-loop {
  0%, 100% { background-position: 0% 0; }
  14.21% { background-position: 14.2857% 0; }
  24.87% { background-position: 28.5714% 0; }
  35.53% { background-position: 42.8571% 0; }
  48.22% { background-position: 57.1429% 0; }
  64.47% { background-position: 71.4286% 0; }
  76.65% { background-position: 85.7143% 0; }
  87.31% { background-position: 100% 0; }
}
.wash-station, .service-counter, .dining-table, .critic-chair { position: absolute; }
.wash-station, .service-counter, .dining-table { filter: drop-shadow(0 3px #2f142483); }
.fruit-veg-shelf {
  position: absolute;
  display: grid;
  grid-template-rows: repeat(3, minmax(0, 1fr));
  padding: 0.45%;
  border: 2px solid var(--wood-edge);
  border-top-color: var(--brass);
  border-right: 4px solid #ac6038;
  background: #71362a;
  box-shadow: 3px 3px #2f142483, inset 0 2px #c57d48;
}
.fruit-veg-shelf-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border-bottom: 3px solid #a35a34;
  background: repeating-linear-gradient(90deg, #512f29 0 47%, #874a30 47% 51%);
}
.fruit-veg-shelf-row img {
  justify-self: center;
  align-self: center;
  width: 86%;
  height: 90%;
  min-height: 0;
  object-fit: contain;
  image-rendering: pixelated;
  filter: drop-shadow(1px 2px #3d2021);
}
.dish-rack {
  position: absolute;
  inset: 0 3% 55%;
  display: flex;
  align-items: end;
  justify-content: space-evenly;
  padding: 0 2% 5%;
  border: 2px solid #382828;
  border-bottom: 3px solid #9e7862;
  background: repeating-linear-gradient(90deg, #755c51 0 6%, #4c3839 6% 12%);
}
.dish-rack i {
  width: 13%;
  height: 79%;
  border: 1px solid #fff0c9;
  background: linear-gradient(90deg, #798c7f 24%, #ededd0 24% 65%, #b5c1a8 65%);
  clip-path: polygon(25% 0, 75% 0, 100% 20%, 100% 90%, 75% 100%, 25% 100%, 0 86%, 0 20%);
}
.dish-rack b {
  width: 15%;
  height: 47%;
  border-right: 2px solid #748e7d;
  background: linear-gradient(#ffeacc 0 22%, #cf9e80 22% 75%, #ad7159 75%);
}
.dishwasher {
  position: absolute;
  inset: 41% 0 0;
  border: 2px solid #33292a;
  background: linear-gradient(#abbeb1 0 9%, #697f78 9% 30%, #a4b3a4 30% 37%, #758983 37% 85%, #4c615e 85%);
  box-shadow: inset 3px 0 #d0cdb0, inset -4px 0 #516762;
}
.dishwasher i {
  position: absolute;
  inset: 42% 18% 13%;
  border: 2px solid #4b605c;
  background: linear-gradient(#465650 0 24%, #839590 24% 88%, #6d8279 88%);
}
.dishwasher b { position: absolute; inset: 15% 13% auto auto; width: 10%; aspect-ratio: 1; background: #f9c565; box-shadow: -4px 0 #83d1a7; }
.service-top {
  position: absolute;
  inset: 0 0 45%;
  border: 2px solid var(--wood-edge);
  border-top-color: var(--brass);
  background: repeating-linear-gradient(0deg, #ab5731 0 21%, #bf723e 21% 44%, #b46736 44% 65%);
  box-shadow: inset 2px 0 #dc8c50, inset -2px 0 #793d2d;
}
.service-front {
  position: absolute;
  inset: 55% 3% 0;
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4%;
  padding: 3%;
  border: 2px solid var(--wood-edge);
  background: #75402c;
}
.service-front i { position: relative; border: 1px solid #452526; box-shadow: inset 1px 1px #b97440; background: #8d4a30; }
.service-front i::after { content: ''; position: absolute; inset: 25% 35% auto; height: 15%; background: var(--brass); box-shadow: 0 1px #452526; }
.ticket-book, .plate, .cup, .cutlery { position: absolute; }
.ticket-book { inset: 23% 37% 27% 46%; background: repeating-linear-gradient(#fff0bd 0 16%, #c59f71 16% 26%); box-shadow: 2px 2px #6e402c; }
.plate {
  width: 25%;
  height: 48%;
  left: 12%;
  top: 24%;
  background: radial-gradient(ellipse, #bdcdbc 0 45%, #f3e7c4 46% 70%, #93735f 71%);
  clip-path: polygon(22% 0, 78% 0, 100% 27%, 100% 73%, 78% 100%, 22% 100%, 0 73%, 0 27%);
}
.cup {
  width: 10%;
  height: 43%;
  right: 13%;
  top: 20%;
  border-right: 2px solid #dfbd8d;
  background: linear-gradient(#4f674e 0 20%, #f5d7a5 20% 75%, #a07c58 75%);
}
.dining-table::after {
  content: '';
  position: absolute;
  inset: 57% 7% 2%;
  border-inline: 3px solid var(--wood-edge);
  background: linear-gradient(90deg, var(--wood) 0 8%, transparent 8% 92%, var(--wood) 92%);
  z-index: -1;
}
.table-cloth {
  position: absolute;
  inset: 0 0 31%;
  border: 2px solid var(--wood-edge);
  border-top-color: #f3b46d;
  box-shadow: 0 3px #612e29, inset 0 -3px #7d3934;
  background: repeating-conic-gradient(#df955d 0% 25%, #ac5347 0% 50%) 0 0 / 15% 45%;
}
.tasting-table .table-cloth {
  background: linear-gradient(90deg, #a56036 12%, #a13e48 12% 88%, #a56036 88%);
  box-shadow: 0 3px #612e29, inset 0 -3px #6b312e, inset 0 3px #da7669;
}
.tasting-plate { left: 36%; }
.cutlery { inset: 31% 33% 24% 64%; background: #dce0cc; box-shadow: 0 1px #662d32; }
.guest-table .plate { left: 14%; width: 22%; }
.guest-table .second-plate { left: 60%; }
.guest-table .plate::before {
  content: '';
  position: absolute;
  inset: 34% 28% 32%;
  background: linear-gradient(90deg, #a85331 0 65%, #739451 65%);
  box-shadow: 0 1px #8a694c;
}
.guest-table .cup { width: 7%; right: auto; }
.guest-table .first-cup { left: 38%; }
.guest-table .second-cup { left: 84%; }
.seated-guest::before, .critic-chair {
  border: 2px solid #58312a;
  border-top: 3px solid #bc7847;
  background: #7a4632;
  box-shadow: inset 2px 0 #a3613c, inset -2px 0 #4e2928;
}
.critic-chair { left: 83.5%; top: 71.8%; width: 4.6%; height: 10%; }
.seated-guest {
  position: absolute;
  bottom: 82%;
  width: 43%;
  aspect-ratio: 1;
  transform: translateX(-50%);
}
.seated-guest::before {
  content: '';
  position: absolute;
  inset: 43% 27% 5%;
}
.guest-suit {
  left: 24%;
  --diner-sheet: url('/images/arcade/fridge-wars/diners/suit.png');
}
.guest-green {
  left: 70%;
  --diner-sheet: url('/images/arcade/fridge-wars/diners/green.png');
}
.diner-sprite {
  position: absolute;
  inset: 0;
  background: var(--diner-sheet) 0 0 / 1200% 100% no-repeat;
  image-rendering: pixelated;
}
@media (prefers-reduced-motion: no-preference) {
  .diner-sprite { animation: diner-eating 1750ms steps(1, end) infinite; }
  .guest-green .diner-sprite { animation-delay: -760ms; }
}
@keyframes diner-eating {
  0%, 100% { background-position: 0% 0; }
  9.143% { background-position: 9.09091% 0; }
  16% { background-position: 18.18182% 0; }
  21.714% { background-position: 27.27273% 0; }
  27.143% { background-position: 36.36364% 0; }
  34.571% { background-position: 45.45455% 0; }
  43.429% { background-position: 54.54545% 0; }
  52.571% { background-position: 63.63636% 0; }
  60.571% { background-position: 72.72727% 0; }
  68% { background-position: 81.81818% 0; }
  76.571% { background-position: 90.90909% 0; }
  86% { background-position: 100% 0; }
}
</style>
