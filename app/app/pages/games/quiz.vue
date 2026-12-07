<script setup lang="ts">
useHead({ title: 'Quiz Showdown' })

const route = useRoute()
const router = useRouter()
const { game, busy, error, sessionExpired, secondsLeft, startGame, loadGame, submitAnswer, nextRound } = useQuiz()
const { play } = useArcadeSound()

const topic = ref('General Science')
const boardRefresh = ref(0)
const boardPanel = ref<{ show: () => void }>()
const motionPaused = shallowRef(false)
const seats = ['rookie', 'player', 'professor', 'joker'] as const
type Seat = typeof seats[number]
const seatNames: Record<Seat, string> = {
  rookie: 'Rookie', player: 'You', professor: 'Professor', joker: 'Joker',
}
const seatPlayStyles: Record<Seat, string> = {
  rookie: 'Quick guesses', player: '', professor: 'Careful analysis', joker: 'Risk-taking comic',
}
const roundResult = computed(() => game.value?.round_open ? null : game.value?.last_round)
const hostPose = computed(() => {
  if (game.value?.round_open) return 'host-suspense'
  const result = roundResult.value
  if (result?.player_correct || Object.values(result?.contestants ?? {}).some(answer => answer.correct)) {
    return 'host-celebration'
  }
  return 'host-intro'
})
const castReaction = computed(() => `${game.value?.id}-${game.value?.round_number}-${game.value?.round_open}`)
const winners = computed(() => {
  if (game.value?.status !== 'finished') return []
  const scores = game.value.scores
  const best = Math.max(...seats.map(seat => scores[seat] ?? 0))
  return seats.filter(seat => scores[seat] === best)
})
const winnerText = computed(() => winners.value.length === 1
  ? winners.value[0] === 'player' ? 'You win!' : `${seatNames[winners.value[0]!]} wins!`
  : `Joint winners · ${winners.value.map(seat => seatNames[seat]).join(', ')}`)

function seatMood(seat: Seat) {
  if (!game.value) return 'idle'
  if (game.value.round_open) return seat === 'player' ? 'lit' : 'idle'
  const round = roundResult.value
  if (!round) return 'idle'
  if (seat === 'player' && round.player_late) return 'late'
  const correct = seat === 'player' ? round.player_correct : round.contestants[seat]?.correct
  return correct ? 'correct' : 'incorrect'
}

function reactionArt(name: string) {
  return `/images/arcade/quiz-showdown/reactions/${name}.png`
}

function portrait(seat: Seat) {
  if (seat === 'player') return arcadeArt('quiz-showdown/portraits/player')
  const mood = seatMood(seat)
  const pose = mood === 'correct' ? (seat === 'joker' ? 'locked-in' : 'correct')
    : mood === 'incorrect' ? (seat === 'joker' ? 'surprised' : 'locked-in')
    : 'thinking'
  return reactionArt(`${seat}-${pose}`)
}

function answerText(seat: Seat) {
  const round = roundResult.value
  if (!round) return seat === 'player' ? 'Pick an answer' : 'Thinking…'
  const choice = seat === 'player' ? round.player_choice : round.contestants[seat]?.choice
  if (choice == null) return 'No answer'
  return round.options[choice] ?? 'No answer'
}

async function startMatch() {
  if (busy.value) return
  void play('quizStart')
  await startGame(topic.value)
  void play(error.value ? 'error' : 'quizQuestion')
}

async function lockAnswer(choice: number) {
  if (busy.value) return
  void play('quizBuzzer')
  await submitAnswer(choice)
  if (error.value) {
    void play('error')
    return
  }
  const result = roundResult.value
  if (!result) return
  if (!result.player_late || secondsLeft.value > 0) {
    void play(result.player_late ? 'quizTime' : result.player_correct ? 'quizCorrect' : 'quizWrong')
  }
  if (game.value?.status === 'finished') {
    void play(winners.value.includes('player') ? 'quizWin' : 'quizFinish', 0.52)
  }
}

async function advanceRound() {
  if (busy.value) return
  void play('panel')
  await nextRound()
  void play(error.value ? 'error' : 'quizQuestion')
}

watch(secondsLeft, (seconds, previous) => {
  if (!game.value?.round_open || seconds >= previous) return
  if (seconds === 0) void play('quizTime')
  else if (seconds <= 5) void play('quizTick')
})

watch(
  () => game.value?.id,
  (id) => {
    if (id && route.query.id !== id) {
      router.replace({ query: { ...route.query, id } })
    }
  },
)

watch(
  () => game.value?.status,
  (status) => {
    if (status === 'finished') {
      boardRefresh.value += 1
    }
  },
)

onMounted(async () => {
  const qId = typeof route.query.id === 'string' ? route.query.id : ''
  if (qId) {
    await loadGame(qId)
  }
})
</script>

<template>
  <div class="arcade-world theme-violet quiz-show">
    <header class="row stage-navigation quiz-navigation">
      <h1>Quiz Showdown</h1>
      <NuxtLink to="/?view=games" class="btn btn-secondary btn-sm">← Back to games</NuxtLink>
      <GameGuide game="quiz" />
      <button type="button" class="btn btn-secondary btn-sm" @click="boardPanel?.show()">Champion Board</button>
      <button type="button" class="btn btn-secondary btn-sm quiz-motion" @click="motionPaused = !motionPaused">
        {{ motionPaused ? 'Resume effects' : 'Pause effects' }}
      </button>
    </header>

    <div v-if="error" class="alert alert-error" role="alert">
      {{ error }}
      <NuxtLink v-if="sessionExpired" :to="{ path: '/login', query: { resumeQuiz: game?.id ?? route.query.id ?? '' } }">
        Sign in
      </NuxtLink>
    </div>

    <section class="pixel-stage quiz-stage"
      :class="{ 'stage-on-air': game?.round_open, 'stage-quiet': motionPaused, 'stage-reveal': roundResult }"
      aria-label="Quiz stage">
      <img :src="arcadeArt('quiz-showdown/stages/audience-scoreboard-stage')" alt="" class="stage-backdrop" />
      <div class="stage-effects" aria-hidden="true">
        <span class="stage-beam beam-left" />
        <span class="stage-beam beam-right" />
        <div class="quiz-crowd crowd-left"><span v-for="person in 14" :key="person" /></div>
        <div class="quiz-crowd crowd-right"><span v-for="person in 14" :key="person" /></div>
        <div v-if="game?.status === 'finished' && !motionPaused" :key="game.id" class="stage-confetti">
          <span v-for="piece in 26" :key="piece" :style="{ '--piece-x': (piece * 37 % 100) + '%', '--piece-delay': (piece % 9) * 85 + 'ms' }" />
        </div>
      </div>
      <div class="quiz-set">
        <div v-if="game" class="stage-screen">
          <div class="row quiz-screen-header">
            <h2>
              {{ game.status === 'finished' ? 'Final scoreboard' : `Round ${game.round_number} / ${game.total_rounds}` }}
            </h2>
            <span v-if="game.round_open" :class="['pill', secondsLeft <= 5 ? 'pill-bad' : 'pill-warn']">
              {{ secondsLeft }}s left
            </span>
            <span v-else class="pill pill-ok">{{ game.status === 'finished' ? 'Match complete' : 'Round complete' }}</span>
          </div>
          <p class="quiz-topic">{{ game.topic }}</p>

          <div v-if="game.round_open && game.question && game.options">
            <p class="quiz-question">{{ game.question }}</p>
            <div class="answer-grid">
              <button
                v-for="(opt, idx) in game.options"
                :key="idx"
                type="button"
                class="btn btn-secondary quiz-answer"
                :disabled="busy"
                @click="lockAnswer(idx)"
              >
                <strong class="answer-key">{{ String.fromCharCode(65 + idx) }}</strong> {{ opt }}
              </button>
            </div>
          </div>

          <div v-else-if="roundResult">
            <p v-if="winners.length" class="quiz-winner">{{ winnerText }}</p>
            <div class="quiz-round-feedback" :class="{ 'quiz-round-correct': roundResult.player_correct }" role="status">
              <template v-if="roundResult.player_late">
                Time expired. No points this round.
              </template>
              <template v-else-if="roundResult.player_correct">
                Correct! +10 points.
              </template>
              <template v-else>
                Incorrect. Correct answer:
                <strong>{{ roundResult.options[roundResult.correct] }}</strong>
              </template>
            </div>

            <details class="quiz-round-notes">
              <summary>Fact check and contestant notes</summary>
              <p>{{ roundResult.fact_checker.line }}</p>
              <ul>
                <li v-for="seat in seats.filter(seat => seat !== 'player')" :key="seat">
                  <strong>{{ seatNames[seat] }}</strong> · {{ roundResult.contestants[seat]?.reason }}
                </li>
              </ul>
            </details>

            <button
              v-if="game.status === 'playing'"
              type="button"
              class="btn"
              :disabled="busy"
              @click="advanceRound"
            >
              Next round
            </button>
            <form v-else class="quiz-start-form" @submit.prevent="startMatch">
              <div class="field">
                <label for="rematch-topic">New match topic</label>
                <input id="rematch-topic" v-model="topic" type="text" class="input" maxlength="40" />
              </div>
              <button type="submit" class="btn" :disabled="busy">{{ busy ? 'Preparing match…' : 'New match' }}</button>
            </form>
          </div>

        </div>

        <div v-else class="stage-screen">
          <h2>Take your seat</h2>
          <p>Choose a topic and play five rounds against three contestants. Pick an answer within 30 seconds to earn 10 points for a correct choice.</p>
          <form class="quiz-start-form" @submit.prevent="startMatch">
            <div class="field">
              <label for="quiz-topic">Topic</label>
              <input id="quiz-topic" v-model="topic" type="text" class="input" maxlength="40" />
            </div>
            <button type="submit" class="btn" :disabled="busy">
              {{ busy ? 'Preparing match…' : 'Start match' }}
            </button>
          </form>
        </div>
        <aside class="quiz-host" aria-label="Quiz host">
          <div :key="castReaction" class="pixel-bubble host-bubble">
            <p>{{ game?.round_open ? 'Time to lock in your answer!' : roundResult?.host.line ?? 'Welcome to Quiz Showdown!' }}</p>
          </div>
          <img :key="hostPose" class="quiz-host-sprite" :src="reactionArt(hostPose)" alt="" />
          <strong class="quiz-host-name">Host</strong>
        </aside>
      </div>
      <ul class="stage-seats" aria-label="Contestant scores">
        <li v-for="seat in seats" :key="seat" class="stage-seat" :class="`stage-seat-${seat}`" :data-mood="seatMood(seat)">
          <div v-if="game" :key="castReaction" class="pixel-bubble seat-bubble" :class="`bubble-${seatMood(seat)}`">
            {{ answerText(seat) }}
            <span v-if="roundResult" class="bubble-verdict">
              {{ seatMood(seat) === 'correct' ? 'Correct' : seat === 'player' && roundResult.player_late
                ? 'Time’s up' : 'Incorrect' }}
            </span>
          </div>
          <div class="seat-figure">
            <span v-if="seat === 'player' && seatMood(seat) === 'incorrect'"
              :key="`miss-${castReaction}`" class="player-miss-mark" aria-hidden="true">×</span>
            <img :key="castReaction" class="seat-portrait" :class="`portrait-${seatMood(seat)}`"
              :src="portrait(seat)" alt="" />
          </div>
          <div class="seat-desk">
            <span class="seat-buzzer" aria-hidden="true" />
            <div class="seat-name">
              <strong>{{ seatNames[seat] }}</strong>
              <small v-if="seatPlayStyles[seat]">{{ seatPlayStyles[seat] }}</small>
            </div>
            <strong class="seat-score" :class="{ 'seat-winner': winners.includes(seat) }">
              {{ game?.scores[seat] ?? 0 }} <small>pts</small>
            </strong>
          </div>
        </li>
      </ul>
    </section>
    <GamePanel ref="boardPanel" title="Quiz Showdown Champion Board">
      <Leaderboard game="quiz" :refresh-key="boardRefresh" />
      <NuxtLink to="/games/quiz/leaderboard" class="btn btn-secondary">Open leaderboard page</NuxtLink>
    </GamePanel>
  </div>
</template>
