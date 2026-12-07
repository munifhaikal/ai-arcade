<script setup lang="ts">
import type { KitchenStation } from '~/utils/arcadeMaps'
import type { KitchenAttempt } from '~/composables/useKitchen'

useHead({ title: 'Fridge Wars' })

const route = useRoute()
const router = useRouter()
const { order, busy, error, startCook, refreshOrder } = useKitchen()
const { play } = useArcadeSound()

const basket = ref<string[]>([])
const allergies = ref<string[]>([])
const customAllergy = ref('')
const allergyError = ref('')
const servings = ref(2)
const boardRefresh = ref(0)
const activeStation = shallowRef<KitchenStation>()
const ingredient = ref('')
const stationError = ref('')
const checking = shallowRef(false)
const stationInput = ref<HTMLInputElement>()
const stationPanel = ref<{ show: () => void; close: () => void }>()
const cookingPanel = ref<{ show: () => void; close: () => void }>()
const resultPanel = ref<{ show: () => void }>()
const boardPanel = ref<{ show: () => void }>()
const presentingOrder = shallowRef(false)
const deliveryRequest = shallowRef(0)
type CrewActor = 'inspector' | 'chef' | 'nutritionist' | 'waiter' | 'critic'
const activePresentation = shallowRef<CrewActor>()
const kitchenBusy = computed(() => busy.value || presentingOrder.value)
let presentationSteps: CrewActor[] = []
let nextPresentationStep = 0
let playback: Promise<void> | undefined
let completeDelivery: (() => void) | undefined
let unmounted = false

onBeforeUnmount(() => {
  unmounted = true
  completeDelivery?.()
})

const allergyOptions = [
  { label: 'Milk / dairy', key: 'dairy' },
  { label: 'Peanuts', key: 'peanut' },
  { label: 'Eggs', key: 'egg' },
  { label: 'Gluten', key: 'gluten' },
  { label: 'Shellfish', key: 'shellfish' },
  { label: 'Tree nuts', key: 'tree nut' },
  { label: 'Soy', key: 'soy' },
  { label: 'Sesame', key: 'sesame' },
]

interface StationResult {
  ingredient: string
  suggested_station: KitchenStation['id'] | null
  outcome: 'accepted' | 'wrong_station' | 'not_food' | 'unrecognized'
}

const stage = computed(() => order.value?.stage ?? order.value?.status)
const heating = computed(() => presentingOrder.value
  ? activePresentation.value === 'chef'
  : stage.value === 'cooking' || stage.value === 'redo')
const readyResult = computed(() => ['served', 'refused', 'failed'].includes(order.value?.status ?? ''))
const cookingAttempts = computed<KitchenAttempt[]>(() => {
  const snapshot = order.value
  if (snapshot?.rounds?.length) return snapshot.rounds
  return snapshot?.served
    ? [{ ...snapshot.served, attempt: snapshot.attempt, allergy_clashes: [] }]
    : []
})
const crewSteps = [
  { actor: 'inspector', label: 'Pantry Inspector', task: 'Checks your basket' },
  { actor: 'chef', label: 'Chef', task: 'Creates the recipe' },
  { actor: 'nutritionist', label: 'Nutritionist', task: 'Reviews the dish' },
  { actor: 'waiter', label: 'Waiter', task: 'Brings it to the critic' },
  { actor: 'critic', label: 'Critic', task: 'Needs 7/10 to pass' },
]
const presentationLabels: Record<CrewActor, string> = {
  inspector: 'Pantry Inspector checks your basket',
  chef: 'Chef prepares the dish',
  nutritionist: 'Nutritionist reviews the dish',
  waiter: 'Waiter brings the dish to the critic',
  critic: 'Critic tastes the dish',
}

const kitchenStage = computed(() => {
  if (presentingOrder.value) {
    const actor = activePresentation.value
    return { actor, label: actor ? presentationLabels[actor] : 'Sending basket to the kitchen' }
  }
  switch (stage.value) {
    case 'queued':
    case 'inspecting':
      return { label: 'Pantry inspection', actor: 'inspector' }
    case 'cooking':
      return { label: 'At the stove', actor: 'chef' }
    case 'redo':
      return { label: 'Back to the stove', actor: 'chef' }
    case 'reviewing':
      return { label: 'Recipe review', actor: 'nutritionist' }
    case 'judging':
      return { label: 'Critic tastes the dish', actor: 'critic' }
    case 'served':
      return { label: 'Dish served', actor: undefined }
    case 'refused':
      return { label: 'Dish refused', actor: undefined }
    case 'failed':
      return { label: 'Order failed', actor: undefined }
    default:
      return { label: 'Gather leftovers', actor: undefined }
  }
})

async function playCrewSteps() {
  while (!unmounted && nextPresentationStep < presentationSteps.length) {
    const actor = presentationSteps[nextPresentationStep++]!
    if (actor === 'chef' && activePresentation.value === 'critic') void play('kitchenRedo')
    activePresentation.value = actor
    void play(actor, actor === 'chef' ? 0.18 : 0)
    if (actor === 'waiter') {
      await new Promise<void>(resolve => {
        completeDelivery = resolve
        deliveryRequest.value++
      })
    } else if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      await nextTick()
      await new Promise<void>(resolve => setTimeout(resolve, 1100))
    }
  }
}

function startCrewPlayback() {
  if (playback || unmounted || nextPresentationStep >= presentationSteps.length) return
  playback = playCrewSteps().finally(() => {
    playback = undefined
    startCrewPlayback()
  })
}

watch(order, (snapshot) => {
  if (!presentingOrder.value || !snapshot) return
  // Status polls can skip several stages. The progress log retains each handoff.
  presentationSteps = snapshot.progress.flatMap<CrewActor>((message) => {
    if (message.startsWith('Inspecting pantry ingredients')) return ['inspector']
    if (message.startsWith('Cooking dish (attempt ')) return ['chef']
    if (message.startsWith('Nutritionist checking the recipe')) return ['nutritionist']
    if (message.startsWith('Critic evaluating attempt ')) return ['waiter', 'critic']
    return []
  })
  startCrewPlayback()
})

function finishDelivery(request: number) {
  if (request !== deliveryRequest.value) return
  completeDelivery?.()
  completeDelivery = undefined
}

function openCookingOptions() {
  if (kitchenBusy.value) return
  void play('kitchenStove')
  cookingPanel.value?.show()
}

watch(
  () => order.value?.id,
  (id) => {
    if (id && route.query.id !== id) {
      router.replace({ query: { ...route.query, id } })
    }
  },
)

watch(
  () => order.value?.status,
  (status) => {
    if (status === 'served' || status === 'refused') boardRefresh.value++
  },
)

onMounted(async () => {
  const qId = typeof route.query.id === 'string' ? route.query.id : ''
  if (qId) await refreshOrder(qId)
})

async function openStation(station: KitchenStation) {
  void play('kitchenStation')
  activeStation.value = station
  ingredient.value = ''
  stationError.value = ''
  await nextTick()
  stationPanel.value?.show()
  stationInput.value?.focus()
}

async function checkIngredient() {
  const station = activeStation.value
  if (!station || checking.value || basket.value.length >= 12) return
  void play('panel')
  checking.value = true
  stationError.value = ''
  try {
    const result = await apiFetch<StationResult>('/api/games/kitchen/ingredients/check', {
      method: 'POST',
      body: JSON.stringify({ station: station.id, ingredient: ingredient.value }),
    })
    if (activeStation.value !== station) return
    if (result.outcome === 'wrong_station') {
      void play('kitchenRejected')
      const destination = kitchenMap.stations.find(item => item.id === result.suggested_station)
      stationError.value = `${result.ingredient} belongs at another station. Try ${destination?.label ?? 'the matching station'}.`
      return
    }
    if (result.outcome === 'not_food' || result.outcome === 'unrecognized') {
      void play('kitchenRejected')
      stationError.value = result.outcome === 'not_food'
        ? 'The pantry inspector only accepts food.'
        : 'The pantry inspector could not recognize this food. Try a simpler name.'
      return
    }
    if (basket.value.includes(result.ingredient)) {
      void play('kitchenRejected')
      stationError.value = 'That leftover is already in your basket.'
      return
    }
    basket.value.push(result.ingredient)
    void play('kitchenPickup')
    stationPanel.value?.close()
  } catch (cause) {
    if (activeStation.value === station) {
      void play('error')
      stationError.value = playerError(cause, 'check this ingredient')
    }
  } finally {
    checking.value = false
  }
}

function removeIngredient(ingredient: string) {
  basket.value = basket.value.filter(item => item !== ingredient)
  void play('kitchenRemove')
}

function toggleAllergy(allergy: string) {
  allergyError.value = ''
  if (allergies.value.includes(allergy)) {
    allergies.value = allergies.value.filter(item => item !== allergy)
  } else if (allergies.value.length < 8) {
    allergies.value.push(allergy)
  } else {
    allergyError.value = 'You can select up to eight allergies.'
  }
}

function addCustomAllergy() {
  const value = customAllergy.value.trim().toLowerCase().replace(/\s+/g, ' ')
  allergyError.value = ''
  if (!value) return true
  if (!/^[a-z][a-z' -]{0,28}[a-z]$/.test(value)) {
    allergyError.value = 'Enter an allergy name with 2–30 letters and spaces.'
    return false
  }
  if (!allergies.value.includes(value)) {
    toggleAllergy(value)
    if (allergyError.value) return false
  }
  customAllergy.value = ''
  return true
}

async function handleCook() {
  if (kitchenBusy.value || !basket.value.length || !addCustomAllergy()) return
  void play('kitchenOrder')
  presentationSteps = []
  nextPresentationStep = 0
  activePresentation.value = undefined
  cookingPanel.value?.close()
  presentingOrder.value = true
  await startCook(basket.value, allergies.value, Number(servings.value) || 2)
  await nextTick()
  while (playback) await playback
  presentingOrder.value = false
  if (unmounted) return
  const status = order.value?.status
  void play(status === 'served' ? 'kitchenServed' : status === 'refused' ? 'kitchenRefused' : 'error')
  if (readyResult.value) resultPanel.value?.show()
}
</script>

<template>
  <div class="arcade-world theme-mint kitchen-screen">
    <header class="row stage-navigation kitchen-header">
      <h1>Fridge Wars</h1>
      <NuxtLink to="/?view=games" class="btn btn-secondary btn-sm">← Back to games</NuxtLink>
      <GameGuide game="kitchen" />
      <button type="button" class="btn btn-secondary btn-sm" @click="boardPanel?.show()">Champion Board</button>
    </header>

    <div class="kitchen-dashboard">
      <aside class="kitchen-basket" aria-label="Kitchen inventory">
        <h2>Basket <span>{{ basket.length }}/12</span></h2>
        <p v-if="!basket.length" class="muted">Start at Fruit &amp; Veg. Select the shelf and try adding a lemon.</p>
        <ul v-else class="kitchen-items">
          <li v-for="item in basket" :key="item">
            <span>{{ item }}</span>
            <button type="button" class="btn btn-secondary btn-sm" :disabled="busy"
              :aria-label="`Remove ${item}`" @click="removeIngredient(item)">×</button>
          </li>
        </ul>
        <p v-if="!kitchenBusy" class="muted">After collecting all the ingredients you want, go to the Stove to start cooking.</p>
        <h3>Allergies</h3>
        <p class="muted">{{ allergies.length ? allergies.join(', ') : 'None selected' }}</p>
        <button type="button" class="btn btn-secondary" :disabled="kitchenBusy" @click="openCookingOptions">Cooking options</button>
        <div class="kitchen-status" role="status">
          <strong>{{ kitchenStage.label }}</strong>
          <p v-if="order?.progress.length && !presentingOrder">{{ order.progress.at(-1) }}</p>
        </div>
        <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>
        <button v-if="readyResult" type="button" class="btn" :disabled="kitchenBusy" @click="resultPanel?.show()">View result</button>
        <h3>Kitchen crew</h3>
        <ol class="kitchen-crew-steps">
          <li v-for="step in crewSteps" :key="step.actor"
            :aria-current="kitchenStage.actor === step.actor ? 'step' : undefined">
            <strong>{{ step.label }}</strong>
            <span>{{ step.task }}</span>
          </li>
        </ol>
      </aside>

      <KitchenMap :disabled="kitchenBusy" :active-crew="kitchenStage.actor" :delivery-request="deliveryRequest" :heating="heating"
        @collect="openStation" @cook="openCookingOptions" @delivery-finished="finishDelivery" />
    </div>

    <GamePanel ref="stationPanel" :title="activeStation?.label ?? 'Ingredient station'" @close="activeStation = undefined">
      <form @submit.prevent="checkIngredient">
        <div class="field">
          <label for="ingredient">Type one ingredient for this station</label>
          <input id="ingredient" ref="stationInput" v-model="ingredient" class="input"
            :aria-describedby="activeStation ? 'station-example' : undefined" maxlength="30" required />
          <small v-if="activeStation" id="station-example" class="muted">Try {{ activeStation.example }}.</small>
        </div>
        <p v-if="basket.length >= 12" class="muted">Your basket is full.</p>
        <p v-if="stationError" class="alert alert-error" role="alert">{{ stationError }}</p>
        <button type="submit" class="btn" :disabled="checking || basket.length >= 12">
          {{ checking ? 'Checking…' : 'Add to basket' }}
        </button>
      </form>
    </GamePanel>

    <GamePanel ref="cookingPanel" title="Cooking options">
      <form @submit.prevent="handleCook">
        <p>{{ basket.length ? basket.join(', ') : 'Add leftovers to your basket before cooking.' }}</p>
        <fieldset class="kitchen-allergies">
          <legend>Choose any allergies</legend>
          <p class="muted">Leave these unselected if there are no allergies for this dish.</p>
          <div class="row">
            <button v-for="option in allergyOptions" :key="option.key" type="button" class="btn btn-sm"
              :class="{ 'btn-secondary': !allergies.includes(option.key) }"
              :aria-pressed="allergies.includes(option.key)" @click="toggleAllergy(option.key)">{{ option.label }}</button>
          </div>
          <div class="field">
            <label for="custom-allergy">Add another allergy</label>
            <div class="row">
              <input id="custom-allergy" v-model="customAllergy" class="input kitchen-custom-field"
                maxlength="30" @keydown.enter.prevent="addCustomAllergy" />
              <button type="button" class="btn btn-secondary" @click="addCustomAllergy">Add</button>
            </div>
          </div>
          <div class="row">
            <button v-for="item in allergies.filter(value => !allergyOptions.some(option => option.key === value))"
              :key="item" type="button" class="btn btn-secondary btn-sm" :aria-label="`Remove allergy ${item}`"
              @click="toggleAllergy(item)">{{ item }} ×</button>
          </div>
          <p v-if="allergyError" class="alert alert-error" role="alert">{{ allergyError }}</p>
        </fieldset>
        <div class="field">
          <label for="servings">Servings</label>
          <input id="servings" v-model.number="servings" type="number" min="1" max="12" class="input" required />
        </div>
        <button type="submit" class="btn" :disabled="busy || !basket.length">Cook dish</button>
      </form>
    </GamePanel>

    <GamePanel ref="resultPanel" title="Kitchen result">
      <template v-if="order">
        <p class="scene-label">{{ kitchenStage.label }} · {{ order.redos }} redos</p>
        <p v-if="order.reason" :class="['alert', order.status === 'failed' ? 'alert-error' : 'alert-info']"
          :role="order.status === 'failed' ? 'alert' : undefined">{{ order.reason }}</p>
        <section v-if="cookingAttempts.length" aria-labelledby="kitchen-attempts-heading" class="kitchen-attempts">
          <h3 id="kitchen-attempts-heading">Cooking attempts</h3>
          <details v-for="(attempt, index) in cookingAttempts" :key="`${order.id}-${attempt.attempt}`"
            :open="index === cookingAttempts.length - 1" class="kitchen-attempt">
            <summary>
              <strong>{{ attempt.attempt === 1 ? 'First attempt' : `Redo ${attempt.attempt - 1}` }}</strong>
              <span> · {{ attempt.recipe.title }}</span>
              <b v-if="attempt.verdict" class="attempt-score">{{ attempt.verdict.score }}/10</b>
              <b v-else class="attempt-flag">Allergy check failed</b>
            </summary>
            <div class="kitchen-attempt-body">
              <template v-if="attempt.verdict">
                <h4>Critic’s comment</h4>
                <p>{{ attempt.verdict.comment }}</p>
                <template v-if="attempt.verdict.improvement">
                  <h4>Suggested improvement</h4>
                  <p>{{ attempt.verdict.improvement }}</p>
                </template>
              </template>
              <p v-else-if="attempt.allergy_clashes.length" class="alert alert-info">
                The allergy check flagged {{ attempt.allergy_clashes.join(', ') }}. The critic did not score this recipe.
              </p>
              <h4>Ingredients</h4>
              <ul><li v-for="(item, itemIndex) in attempt.recipe.ingredients" :key="itemIndex">{{ item }}</li></ul>
              <h4>Cooking steps</h4>
              <ol><li v-for="(step, stepIndex) in attempt.recipe.steps" :key="stepIndex">{{ step }}</li></ol>
              <p class="muted"><strong>{{ attempt.nutrition.calories_per_serving }} kcal per serving</strong></p>
              <p v-if="attempt.nutrition.tip" class="muted">{{ attempt.nutrition.tip }}</p>
            </div>
          </details>
        </section>
        <details class="order-log">
          <summary>Kitchen log</summary>
          <ul><li v-for="(line, index) in order.progress" :key="index">{{ line }}</li></ul>
        </details>
      </template>
    </GamePanel>

    <GamePanel ref="boardPanel" title="Fridge Wars Champion Board">
      <Leaderboard game="kitchen" :refresh-key="boardRefresh" />
      <NuxtLink to="/games/kitchen/leaderboard" class="btn btn-secondary kitchen-board-link">Open leaderboard page</NuxtLink>
    </GamePanel>
  </div>
</template>

<style scoped>
.kitchen-attempts { margin-bottom: 1rem; }
.kitchen-attempt {
  margin-bottom: 0.45rem;
  border: 1px solid var(--kitchen-trim);
  background: #332023;
  overflow-wrap: anywhere;
}
.kitchen-attempt summary {
  padding: 0.6rem 0.7rem;
  cursor: pointer;
}
.kitchen-attempt summary::marker { color: #e3a774; }
.kitchen-attempt summary:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.attempt-score, .attempt-flag {
  display: inline-block;
  margin-inline-start: 0.55em;
  color: #ffda9f;
}
.kitchen-attempt-body { border-top: 1px solid var(--kitchen-trim); padding: 0.6rem 0.85rem; }
.kitchen-attempt-body h4 { margin: 0.5rem 0 0.25rem; }
.kitchen-attempt-body p, .kitchen-attempt-body ul, .kitchen-attempt-body ol { margin: 0 0 0.65rem; }
</style>
