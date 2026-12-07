import { apiFetch, ArcadeApiError, playerError } from './useApi'

export interface QuizState {
  id: string
  topic: string
  status: 'playing' | 'finished'
  round_number: number
  total_rounds: number
  round_open: boolean
  question: string | null
  options: string[] | null
  deadline: number | null
  seconds_remaining: number
  scores: Record<string, number>
  last_round: {
    round: number
    question: string
    options: string[]
    correct: number
    player_choice: number | null
    player_late: boolean
    player_correct: boolean
    fact_checker: { valid: boolean; line: string }
    host: { line: string }
    contestants: Record<string, { choice: number; reason: string; correct: boolean }>
    scores: Record<string, number>
  } | null
}

export function useQuiz() {
  const game = ref<QuizState | null>(null)
  const busy = ref(false)
  const error = ref('')
  const sessionExpired = ref(false)
  const { user } = useAuth()
  const secondsLeft = ref(0)
  let timerId: ReturnType<typeof setInterval> | null = null

  function showError(cause: unknown, action: string) {
    sessionExpired.value = cause instanceof ArcadeApiError && cause.status === 401
    if (sessionExpired.value) user.value = null
    error.value = playerError(cause, action)
  }

  function syncCountdown() {
    if (timerId) {
      clearInterval(timerId)
      timerId = null
    }
    if (!game.value || !game.value.round_open || !game.value.deadline) {
      secondsLeft.value = 0
      return
    }
    const update = () => {
      if (!game.value?.deadline) {
        secondsLeft.value = 0
        return
      }
      secondsLeft.value = Math.max(0, Math.ceil(game.value.deadline - Date.now() / 1000))
    }
    update()
    timerId = setInterval(update, 500)
  }

  onBeforeUnmount(() => {
    if (timerId) clearInterval(timerId)
  })

  async function startGame(topic: string) {
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<QuizState>('/api/games/quiz/games', {
        method: 'POST',
        body: JSON.stringify({ topic: topic.trim() || null }),
      })
      syncCountdown()
    } catch (cause) {
      showError(cause, 'start Quiz Showdown')
    } finally {
      busy.value = false
    }
  }

  async function loadGame(id: string) {
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<QuizState>(`/api/games/quiz/games/${id}`)
      syncCountdown()
    } catch (cause) {
      showError(cause, 'open the saved quiz')
    } finally {
      busy.value = false
    }
  }

  async function submitAnswer(choice: number) {
    if (!game.value) return
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<QuizState>(`/api/games/quiz/games/${game.value.id}/answer`, {
        method: 'POST',
        body: JSON.stringify({ choice, round: game.value.round_number }),
      })
      syncCountdown()
    } catch (cause) {
      showError(cause, 'submit your answer')
    } finally {
      busy.value = false
    }
  }

  async function nextRound() {
    if (!game.value) return
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<QuizState>(`/api/games/quiz/games/${game.value.id}/next`, {
        method: 'POST',
        body: JSON.stringify({}),
      })
      syncCountdown()
    } catch (cause) {
      showError(cause, 'open the next round')
    } finally {
      busy.value = false
    }
  }

  return {
    game,
    busy,
    error,
    sessionExpired,
    secondsLeft,
    startGame,
    loadGame,
    submitAnswer,
    nextRound,
  }
}
