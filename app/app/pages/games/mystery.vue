<script setup lang="ts">
import type { MysteryState } from '~/composables/useMystery'

useHead({ title: 'Midnight Mansion' })

const route = useRoute()
const router = useRouter()
const { play } = useArcadeSound()
const {
  game,
  streamingReply,
  busy,
  error,
  startGame,
  loadGame,
  askSuspect,
  searchRoom,
  consultFiles,
  accuse,
  confirmAccusation,
} = useMystery()

const selectedSuspect = ref('s1')
const question = ref('')
const fileQuery = ref('')
const accuseSuspect = ref('s1')
const accuseWeapon = ref('')
const boardRefresh = ref(0)
type ManorPanel = 'notebook' | 'suspects' | 'accuse' | 'verdict' | 'leaderboard'
const manorPanel = ref<{ show: () => void; close: () => void }>()
const panelView = ref<ManorPanel>('notebook')
const seenClues = ref(0)
const panelTitles: Record<ManorPanel, string> = {
  notebook: 'Case notebook', suspects: 'Interrogation room',
  accuse: 'Final accusation', verdict: 'Case verdict', leaderboard: 'Midnight Mansion Champion Board',
}
const suspectArt: Record<string, string> = {
  s1: 'clara-vance', s2: 'julian-mercer', s3: 'arthur-pendelton', s4: 'evelyn-cross', s5: 'victor-hale',
}
const roomId = ref('r5')
const upstairsOpen = shallowRef(false)
const focusedArea = ref('')
const roomHeading = ref<HTMLHeadingElement>()
const roomArt: Record<string, string> = {
  r5: 'midnight-mansion/scenes/entrance-hall',
  r1: 'midnight-mansion/rooms/study',
  r2: 'midnight-mansion/rooms/conservatory',
  r3: 'midnight-mansion/rooms/gallery',
  r4: 'midnight-mansion/rooms/pantry',
  r6: 'midnight-mansion/rooms/bedroom',
}
type ScenePoint = readonly [left: number, top: number]
const areaPoints: Record<string, Record<string, ScenePoint>> = {
  r5: { main: [50, 69], hearth: [23, 61], drinks: [83, 77], window: [50, 24] },
  r3: { main: [50, 53], hall: [85, 42], annex: [67, 32], seats: [24, 72] },
  r4: { main: [52, 84], shelves: [19, 41], cold: [80, 41], counter: [57, 55] },
  r2: { main: [44, 72], garden: [48, 47], store: [22, 39], water: [78, 62] },
  r1: { main: [46, 80], desk: [83, 75], hearth: [21, 60], books: [49, 38] },
  r6: { main: [52, 72], bedside: [42, 47], wardrobe: [14, 37], dressing: [84, 48] },
}
const loungeExits = [
  { id: 'r3', direction: '←', point: [14, 32] },
  { id: 'r4', direction: '→', point: [87, 32] },
  { id: 'r2', direction: '↓', point: [50, 89] },
] as const
const upstairsExits = [
  { id: 'r1', direction: '←', point: [28, 47] },
  { id: 'r6', direction: '→', point: [72, 47] },
] as const
const locations = computed(() => game.value?.case.locations ?? [])
const room = computed(() => locations.value.find(location => location.id === roomId.value))
const activeArea = computed(() => room.value?.areas.find(area => area.id === focusedArea.value))
const areaClue = computed(() => game.value?.clues.find(clue => clue.room === roomId.value && clue.area === focusedArea.value))
const visibleEvidence = computed(() => game.value?.main_evidence_rooms.includes(roomId.value))
const exits = computed(() => roomId.value === 'r5'
  ? upstairsOpen.value ? upstairsExits : loungeExits
  : [{ id: 'r5', direction: '↩', point: [18, 89] as const }])

function positionInScene(point: ScenePoint = [50, 50]) {
  return { left: `${point[0]}%`, top: `${point[1]}%` }
}

function areaStatus(id: string) {
  if (game.value?.clues.some(clue => clue.room === roomId.value && clue.area === id)) return 'Evidence logged'
  if (isSearched(roomId.value, id)) return 'Checked'
  if (id === 'main' && visibleEvidence.value) return 'Evidence visible'
  return 'Unsearched'
}

function isSearched(room: string, area: string) {
  return game.value?.searched_rooms.includes(room) || game.value?.searched_areas.includes(`${room}:${area}`)
}

function roomName(id: string) {
  return locations.value.find(location => location.id === id)?.name ?? id
}

function roomProgress(id: string) {
  const areas = locations.value.find(location => location.id === id)?.areas ?? []
  return `${areas.filter(area => isSearched(id, area.id)).length}/${areas.length}`
}

const notebook = computed(() => {
  const groups: Record<string, { id: string; text: string; area: string | undefined }[]> = {}
  for (const clue of game.value?.clues ?? []) {
    const location = locations.value.find(item => item.id === clue.room)
    const clues = groups[location?.name ?? 'Other clues'] ??= []
    clues.push({ ...clue, area: location?.areas.find(area => area.id === clue.area)?.name })
  }
  return groups
})
const activeSuspect = computed(() => game.value?.case.suspects.find(suspect => suspect.id === selectedSuspect.value))
const investigationOpen = computed(() => game.value?.status === 'playing')
const weaponChoices = computed(() => game.value?.case.weapons.filter(
  weapon => game.value?.discovered_weapons.includes(weapon.id),
) ?? [])
const canReviewAccusation = computed(() => Boolean(accuseSuspect.value)
  && weaponChoices.value.some(weapon => weapon.id === accuseWeapon.value))
const caseFinished = computed(() => game.value?.status === 'won' || game.value?.status === 'lost')
const lastClue = computed(() => game.value?.clues.at(-1)?.text)
const caseFileNames: Record<string, string> = {
  'police_notes.md': 'Police notes',
  'witness_statements.md': 'Witness records',
  'correspondence.md': 'Correspondence',
}

function presentFile(entry: MysteryState['history'][number]) {
  const sourceLine = /(?:^|\s+)Sources?:\s*([^\n]+)$/i.exec(entry.text)
  const sources = entry.sources ?? sourceLine?.[1]?.match(/[\w-]+\.md\b/g) ?? []
  const answer = sourceLine && sources.length ? entry.text.slice(0, sourceLine.index).trim() : entry.text
  const technicalLegacyNote = /\bfoxglove\b/i.test(answer)
    && /\b(?:alkaloids?|glycosides?|lethal dose|cardiac arrest)\b/i.test(answer)
  const references = entry.file_references ?? sources.map(source => ({ source, heading: undefined }))
  const cluesFrom = [...new Set(references.map(({ source, heading }) =>
    heading || caseFileNames[source] || source.replace(/\.md$/i, '').replace(/[_-]+/g, ' '),
  ))]
  return {
    text: technicalLegacyNote ? 'The lab found traces of foxglove in the tea. That suggests the drink was tampered with.' : answer,
    cluesFrom,
  }
}
const fileHistory = computed(() => game.value?.history.map(entry => ({
  ...entry,
  ...(entry.who === 'files' ? presentFile(entry) : { cluesFrom: [] }),
})) ?? [])
const lastFile = computed(() => fileHistory.value.findLast(entry => entry.who === 'files'))
const lastVerdict = computed(() => game.value?.history.findLast(entry => entry.who === 'judge')?.text)
const lastAnswer = computed(() => {
  const suspect = activeSuspect.value
  if (!suspect) return undefined
  return game.value?.history.findLast(entry => entry.who === suspect.id)?.text
})

function speakerName(who: string) {
  const suspect = game.value?.case.suspects.find(suspect => suspect.id === who)
  return suspect ? `Suspect’s words · ${suspect.name}` : who
}

watch(
  () => game.value?.id,
  (id) => {
    if (id && route.query.id !== id) {
      router.replace({ query: { ...route.query, id } })
    }
    seenClues.value = 0
    selectedSuspect.value = game.value?.case.suspects[0]?.id ?? ''
    accuseSuspect.value = selectedSuspect.value
    accuseWeapon.value = ''
    roomId.value = 'r5'
    upstairsOpen.value = false
    focusedArea.value = ''
    question.value = ''
    fileQuery.value = ''
  },
)

watch(
  () => game.value?.status,
  (status) => {
    if (status === 'won' || status === 'lost') {
      boardRefresh.value += 1
      void openPanel('verdict')
    } else if (status === 'awaiting_confirmation') {
      void openPanel('accuse')
    }
  },
)

onMounted(async () => {
  const qId = typeof route.query.id === 'string' ? route.query.id : ''
  if (qId) {
    await loadGame(qId)
  } else {
    await startGame()
  }
})

async function handleAsk() {
  const q = question.value.trim()
  if (!q || busy.value || !investigationOpen.value || !game.value?.remaining_questions) return
  void play('manorAsk')
  question.value = ''
  await askSuspect(selectedSuspect.value, q)
  void play(error.value ? 'error' : 'manorReply')
}

async function handleFiles() {
  const q = fileQuery.value.trim()
  if (!q || busy.value || !investigationOpen.value) return
  void play('manorNotebook')
  fileQuery.value = ''
  await consultFiles(q)
  void play(error.value ? 'error' : 'manorFiles')
}

async function visitRoom(id: string) {
  if (busy.value || roomId.value === id) return
  void play('manorDoor')
  roomId.value = id
  focusedArea.value = ''
  upstairsOpen.value = false
  await nextTick()
  roomHeading.value?.focus({ preventScroll: true })
}

async function inspectArea(id: string) {
  if (busy.value) return
  focusedArea.value = id
  if (!investigationOpen.value || isSearched(roomId.value, id)) return
  const clues = game.value?.clues.length ?? 0
  void play('manorSearch')
  await searchRoom(roomId.value, id)
  const foundClue = (game.value?.clues.length ?? 0) > clues
  void play(error.value ? 'error' : foundClue ? 'manorClue' : 'manorEmpty', 0.08)
}

async function openPanel(view: ManorPanel, withSound = false) {
  if (withSound) void play(view === 'notebook' ? 'manorNotebook' : view === 'accuse' ? 'manorAccuse' : 'panel')
  panelView.value = view
  if (view === 'notebook') seenClues.value = game.value?.clues.length ?? 0
  await nextTick()
  manorPanel.value?.show()
}

async function startNewCase() {
  void play('manorCase')
  const previousId = game.value?.id
  await startGame()
  if (game.value?.id !== previousId) manorPanel.value?.close()
}

function toggleStairs() {
  upstairsOpen.value = !upstairsOpen.value
  void play('manorStairs')
}

async function resolveAccusation(confirmed: boolean) {
  void play(confirmed ? 'manorAccuse' : 'panel')
  await confirmAccusation(confirmed)
  if (error.value) void play('error')
  else if (confirmed && caseFinished.value) void play(game.value?.status === 'won' ? 'manorSolved' : 'manorLost', 0.22)
  if (!confirmed && investigationOpen.value) manorPanel.value?.close()
}

async function reviewAccusation() {
  if (!busy.value && investigationOpen.value && canReviewAccusation.value) {
    await accuse(accuseSuspect.value, accuseWeapon.value)
  }
}
</script>

<template>
  <div class="arcade-world theme-amber mansion-screen">
    <header class="row stage-navigation manor-header">
      <h1>Midnight Mansion</h1>
      <NuxtLink to="/?view=games" class="btn btn-secondary btn-sm">← Back to games</NuxtLink>
      <GameGuide game="mystery" />
      <button class="btn btn-secondary btn-sm" type="button" :disabled="busy" @click="startNewCase">New case</button>
      <button class="btn btn-secondary btn-sm" type="button" @click="openPanel('leaderboard', true)">Champion Board</button>
    </header>

    <div v-if="game" class="mansion-dashboard">
      <aside class="manor-sidebar" aria-label="Case tools">
        <span class="manor-place">Blackthorn Manor</span>
        <h2>{{ game.case.title }}</h2>
        <p class="manor-counters">
          <span><strong>{{ game.clues.length }}</strong> clues</span>
          <span><strong>{{ game.remaining_questions }}/{{ game.max_questions }}</strong> questions left</span>
        </p>
        <nav class="manor-tools" aria-label="Detective tools">
          <button type="button" @click="openPanel('notebook', true)">
            <img :src="arcadeArt('midnight-mansion/ui/open-notebook')" alt="" />
            <span>Notebook<span v-if="game.clues.length > seenClues" class="new-clues">New clues</span></span>
          </button>
          <button type="button" @click="openPanel('suspects', true)">
            <img class="suspect-silhouette" :src="arcadeArt('midnight-mansion/portraits/unknown-suspect')" alt="" />
            <span>Interrogate</span>
          </button>
          <button v-if="caseFinished" type="button" @click="openPanel('verdict', true)">View verdict</button>
          <button v-else type="button" class="manor-accuse" :disabled="busy" @click="openPanel('accuse', true)">
            {{ game.pending_confirmation ? 'Review accusation' : 'Make accusation' }}
          </button>
        </nav>
        <div class="manor-dialogue manor-field-note" role="status">
          <strong>{{ caseFinished ? 'Case ended' : lastClue ? 'Latest clue' : 'Investigation' }}</strong>
          <p>{{ caseFinished ? 'Open the verdict to review the outcome.' : lastClue ?? 'Start with a ◇ marker in the Lounge. Search for evidence that points to a suspect and a weapon.' }}</p>
        </div>
        <p v-if="error" class="alert alert-error" role="alert">{{ error }}</p>
      </aside>

      <section v-if="room" class="manor-map" aria-labelledby="manor-room-title">
        <div class="manor-room-header">
          <h2 id="manor-room-title" ref="roomHeading" tabindex="-1">{{ room.name }}</h2>
          <span>{{ roomProgress(room.id) }} areas checked</span>
        </div>
        <div class="manor-room-frame">
          <div class="manor-room-art">
            <img :key="roomId" :src="arcadeArt(roomArt[roomId]!)" alt="" />
            <nav aria-label="Room exits">
              <button v-if="roomId === 'r5'" type="button"
                class="manor-hotspot manor-exit" :style="positionInScene(upstairsOpen ? [50, 70] : [50, 47])"
                :aria-expanded="upstairsOpen" :disabled="busy" @click="toggleStairs">
                <span aria-hidden="true">{{ upstairsOpen ? '×' : '↑' }}</span>
                {{ upstairsOpen ? 'Close stairs' : 'Upstairs' }}
              </button>
              <button v-for="exit in exits" :key="exit.id" type="button"
                class="manor-hotspot manor-exit" :style="positionInScene(exit.point)"
                :disabled="busy" @click="visitRoom(exit.id)">
                <span aria-hidden="true">{{ exit.direction }}</span> {{ roomName(exit.id) }}
              </button>
            </nav>
            <div v-if="!upstairsOpen" role="group" :aria-label="`Search areas in ${room.name}`">
              <button v-for="area in room.areas" :key="area.id" type="button" class="manor-hotspot manor-inspect"
                :style="positionInScene(areaPoints[room.id]?.[area.id])"
                :data-status="areaStatus(area.id)" :aria-label="`Inspect ${area.name}. ${areaStatus(area.id)}`"
                :disabled="busy || (!investigationOpen && !isSearched(room.id, area.id))"
                :aria-pressed="focusedArea === area.id" @click="inspectArea(area.id)">
                <span class="manor-inspect-icon" aria-hidden="true">{{ areaStatus(area.id) === 'Checked' ? '✓' : '◇' }}</span>
                <span class="manor-inspect-label" aria-hidden="true">{{ area.name }}</span>
              </button>
            </div>
          </div>
        </div>
        <div class="manor-dialogue manor-search-result" role="status">
          <template v-if="activeArea">
            <strong>{{ activeArea.name }}</strong>
            <p>{{ busy ? 'Searching…' : areaClue ? areaClue.text : game.searched_areas.includes(`${room.id}:${activeArea.id}`) ? 'No evidence found here.' : isSearched(room.id, activeArea.id) ? 'Area checked.' : 'Search not completed.' }}</p>
          </template>
          <template v-else>
            <strong>Field notes</strong>
            <p>{{ caseFinished ? 'Review your notebook for the evidence collected in this case.' : upstairsOpen ? 'Choose Study or Bedroom to continue upstairs.' : 'Select a ◇ marker to search this room, or a named exit to move. A ✓ marks a checked area.' }}</p>
          </template>
        </div>
      </section>
    </div>

    <div v-else class="manor-empty" role="status">
      <p v-if="error" class="alert alert-error" role="alert">{{ error }}</p>
      <p v-else>Opening the case file…</p>
    </div>

    <GamePanel ref="manorPanel" :title="panelTitles[panelView]">
      <template v-if="panelView === 'leaderboard'">
        <Leaderboard game="mystery" :refresh-key="boardRefresh" />
        <NuxtLink to="/games/mystery/leaderboard" class="btn btn-secondary">Open leaderboard page</NuxtLink>
      </template>

      <template v-else-if="game">
        <p v-if="error" class="alert alert-error" role="alert">{{ error }}</p>

        <template v-if="panelView === 'notebook'">
          <p v-if="!game.clues.length" class="muted">Clues you find by searching room markers will appear here.</p>
          <section v-for="(clues, room) in notebook" :key="room" class="notebook-entry">
            <h3>{{ room }}</h3>
            <ul><li v-for="clue in clues" :key="clue.id"><strong v-if="clue.area">{{ clue.area }} · </strong>{{ clue.text }}</li></ul>
          </section>
          <details class="manor-disclosure">
            <summary>Case Files</summary>
            <form v-if="investigationOpen" @submit.prevent="handleFiles">
              <div class="field">
                <label for="file-query">Search police notes and case documents</label>
                <div class="row">
                  <input id="file-query" v-model="fileQuery" class="input interrogation-question"
                    placeholder="e.g. the victim’s last visitor" required />
                  <button type="submit" class="btn" :disabled="busy">{{ busy ? 'Searching…' : 'Search files' }}</button>
                </div>
              </div>
            </form>
            <div v-if="lastFile" class="manor-dialogue" role="status">
              <strong>Latest file search</strong>
              <p>{{ lastFile.text }}</p>
              <small v-if="lastFile.cluesFrom.length">Clue from · {{ lastFile.cluesFrom.join(', ') }}</small>
            </div>
            <p v-else class="muted">Search the records to check a clue or a suspect’s story.</p>
          </details>
          <details class="manor-disclosure case-dossiers">
            <summary>Suspect dossiers</summary>
            <ul class="cast-list">
              <li v-for="s in game.case.suspects" :key="s.id" class="cast-card">
                <img :src="arcadeArt(`midnight-mansion/portraits/${suspectArt[s.id] ?? 'unknown-suspect'}`)" alt="" />
                <div>
                  <strong>{{ s.name }}</strong>
                  <div class="scene-label">{{ s.role }}</div>
                  <div class="muted">{{ s.alibi }}</div>
                </div>
              </li>
            </ul>
          </details>
          <details class="manor-disclosure">
            <summary>Investigation history</summary>
            <div class="feed manor-history">
              <div v-for="(entry, index) in fileHistory" :key="index" class="feed-item">
                <div class="feed-who">{{ speakerName(entry.who) }}</div>
                {{ entry.text }}
                <small v-if="entry.cluesFrom.length">Clue from · {{ entry.cluesFrom.join(', ') }}</small>
              </div>
            </div>
          </details>
        </template>

        <template v-else-if="panelView === 'suspects'">
          <div v-if="activeSuspect" class="pixel-stage interrogation-stage">
            <img class="stage-backdrop" :src="arcadeArt('midnight-mansion/scenes/interrogation-room')" alt="" />
            <Transition name="suspect-enter" mode="out-in">
              <figure :key="activeSuspect.id" class="interrogation-suspect">
                <img :src="arcadeArt(`midnight-mansion/portraits/${suspectArt[activeSuspect.id] ?? 'unknown-suspect'}`)" alt="" />
                <figcaption>{{ activeSuspect.name }}</figcaption>
              </figure>
            </Transition>
          </div>
          <div class="manor-dialogue" :aria-busy="Boolean(streamingReply)" aria-live="polite">
            <strong>{{ activeSuspect?.name }}</strong>
            <p>{{ streamingReply || lastAnswer || activeSuspect?.alibi || 'Choose a suspect to begin.' }}</p>
          </div>
          <p class="scene-label">{{ game.remaining_questions }} of {{ game.max_questions }} questions left</p>
          <p v-if="investigationOpen" class="muted">
            {{ game.remaining_questions
              ? 'Pick a suspect and ask about a clue or their whereabouts. Each question uses one turn.'
              : 'You’ve used all your questions. You can still search rooms and review the notebook.' }}
          </p>
          <form @submit.prevent="handleAsk">
            <div class="field">
              <label for="suspect-select">Suspect</label>
              <select id="suspect-select" v-model="selectedSuspect" class="select" :disabled="busy">
                <option v-for="s in game.case.suspects" :key="s.id" :value="s.id">{{ s.name }} ({{ s.role }})</option>
              </select>
            </div>
            <div class="row">
              <input v-model="question" class="input interrogation-question" aria-label="Question for the suspect"
                placeholder="e.g. Where were you when it happened?" maxlength="200" required :disabled="!investigationOpen || !game.remaining_questions" />
              <button type="submit" class="btn" :disabled="busy || !investigationOpen || !game.remaining_questions">Ask</button>
            </div>
          </form>
        </template>

        <template v-else-if="panelView === 'accuse'">
          <div v-if="game.pending_confirmation" class="manor-dialogue">
            <strong>{{ game.pending_confirmation.prompt }}</strong>
            <p>Accusing <b>{{ game.case.suspects.find(suspect => suspect.id === game?.pending_confirmation?.suspect_id)?.name }}</b> with
              <b>{{ game.case.weapons.find(weapon => weapon.id === game?.pending_confirmation?.weapon_id)?.name }}</b>. A wrong accusation ends the case.</p>
          </div>
          <div v-if="game.pending_confirmation" class="row manor-panel-actions">
            <button type="button" class="btn btn-danger" :disabled="busy" @click="resolveAccusation(true)">Yes, accuse now</button>
            <button type="button" class="btn btn-secondary" :disabled="busy" @click="resolveAccusation(false)">Keep investigating</button>
          </div>
          <form v-else-if="investigationOpen" @submit.prevent="reviewAccusation">
            <div class="field">
              <label for="accused-suspect">Suspect</label>
              <select id="accused-suspect" v-model="accuseSuspect" class="select">
                <option v-for="s in game.case.suspects" :key="s.id" :value="s.id">{{ s.name }}</option>
              </select>
            </div>
            <div v-if="weaponChoices.length" class="field">
              <label for="accused-weapon">Weapon</label>
              <select id="accused-weapon" v-model="accuseWeapon" class="select" required>
                <option value="" disabled>Choose a discovered weapon</option>
                <option v-for="w in weaponChoices" :key="w.id" :value="w.id">{{ w.name }}</option>
              </select>
            </div>
            <p v-else class="muted" role="status"><strong>No weapon discovered.</strong> Keep searching the ◇ markers in the manor. You can only accuse with a weapon you’ve found.</p>
            <button type="submit" class="btn btn-danger" :disabled="busy || !canReviewAccusation">Review accusation</button>
          </form>
        </template>

        <template v-else-if="panelView === 'verdict' && caseFinished">
          <div :key="game.id" class="verdict-scene" :class="game.status === 'won' ? 'verdict-jail' : 'verdict-court'">
            <template v-if="game.status === 'won'">
              <img :src="arcadeArt(`midnight-mansion/portraits/${suspectArt[game.verdict?.suspect_id ?? ''] ?? 'unknown-suspect'}`)" alt="" />
              <div class="jail-bars" aria-hidden="true" />
              <p>The culprit is behind bars.</p>
            </template>
            <template v-else>
              <div class="court-stamp" aria-hidden="true">§</div>
              <p>You’ve been summoned to answer for your accusation in court.</p>
            </template>
          </div>
          <div class="manor-dialogue">
            <strong>{{ game.status === 'won' ? 'Case closed' : 'Accusation failed' }}</strong>
            <p v-if="lastVerdict">{{ lastVerdict }}</p>
          </div>
          <button type="button" class="btn manor-panel-actions" :disabled="busy" @click="startNewCase">Open a new case</button>
        </template>
      </template>
    </GamePanel>
  </div>
</template>
