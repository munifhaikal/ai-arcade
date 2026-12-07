import { apiFetch, formatApiError, playerError } from './useApi'

export interface MysteryState {
  id: string
  status: 'playing' | 'awaiting_confirmation' | 'won' | 'lost'
  questions_used: number
  max_questions: number
  remaining_questions: number
  clues: Array<{ id: string; text: string; room: string; area: string | null }>
  searched_rooms: string[]
  searched_areas: string[]
  main_evidence_rooms: string[]
  discovered_weapons: string[]
  history: Array<{
    who: string
    text: string
    sources?: string[]
    file_references?: Array<{ source: string; heading?: string }>
  }>
  pending_confirmation: { prompt: string; suspect_id: string; weapon_id: string } | null
  verdict: { correct: boolean; suspect_id: string; weapon_id: string } | null
  case: {
    title: string
    suspects: Array<{ id: string; name: string; role: string; alibi: string }>
    rooms: Array<{ id: string; name: string }>
    locations: Array<{ id: string; name: string; areas: Array<{ id: string; name: string }> }>
    weapons: Array<{ id: string; name: string }>
  }
}

export function useMystery() {
  const game = ref<MysteryState | null>(null)
  const streamingReply = ref('')
  const busy = ref(false)
  const error = ref('')

  async function startGame() {
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<MysteryState>('/api/games/mystery/games', {
        method: 'POST',
        body: JSON.stringify({}),
      })
    } catch (cause) {
      error.value = playerError(cause, 'start Midnight Mansion')
    } finally {
      busy.value = false
    }
  }

  async function loadGame(id: string) {
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<MysteryState>(`/api/games/mystery/games/${id}`)
    } catch (cause) {
      error.value = playerError(cause, 'open the saved case')
    } finally {
      busy.value = false
    }
  }

  async function askSuspect(suspect: string, question: string) {
    if (!game.value) return
    busy.value = true
    error.value = ''
    streamingReply.value = ''

    const path = `/api/games/mystery/games/${game.value.id}/ask`
    try {
      const resp = await fetch(path, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
        },
        credentials: 'include',
        body: JSON.stringify({ suspect, question }),
      })

      if (!resp.ok) {
        const errData = await resp.json().catch(() => null)
        throw formatApiError(resp.status, errData, resp.headers.get('retry-after'), path, 'POST')
      }

      const contentType = (resp.headers.get('content-type') || '').toLowerCase()
      if (!contentType.includes('text/event-stream') || !resp.body) {
        game.value = await resp.json()
        return
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      try {
        while (true) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const frames = buffer.split('\n\n')
          buffer = frames.pop() || ''

          for (const frame of frames) {
            let ev = 'message'
            let dataLine = ''
            for (const line of frame.split('\n')) {
              if (line.startsWith('event:')) ev = line.slice(6).trim()
              if (line.startsWith('data:')) dataLine += line.slice(5).trim()
            }
            if (!dataLine) continue
            const payload = JSON.parse(dataLine)
            if (ev === 'chunk') {
              streamingReply.value += payload.text || ''
            } else if (ev === 'done') {
              game.value = payload
              return
            } else if (ev === 'error') {
              const status = payload.code === 'daily_budget_reached' ? 429 : 502
              const retry = payload.retry_after ? String(payload.retry_after) : null
              throw formatApiError(status, { error: payload }, retry, path, 'POST')
            }
          }
        }
        error.value = 'The suspect’s reply was interrupted. Reload the case to check whether your question was recorded.'
      } finally {
        reader.releaseLock()
      }
    } catch (cause) {
      error.value = playerError(cause, 'ask the suspect')
    } finally {
      busy.value = false
      streamingReply.value = ''
    }
  }

  async function searchRoom(room: string, area: string) {
    if (!game.value) return
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<MysteryState>(`/api/games/mystery/games/${game.value.id}/search`, {
        method: 'POST',
        body: JSON.stringify({ room, area }),
      })
    } catch (cause) {
      error.value = playerError(cause, 'search this spot')
    } finally {
      busy.value = false
    }
  }

  async function consultFiles(query: string) {
    if (!game.value) return
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<MysteryState>(`/api/games/mystery/games/${game.value.id}/files`, {
        method: 'POST',
        body: JSON.stringify({ query }),
      })
    } catch (cause) {
      error.value = playerError(cause, 'search the case files')
    } finally {
      busy.value = false
    }
  }

  async function accuse(suspect: string, weapon: string) {
    if (!game.value) return
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<MysteryState>(`/api/games/mystery/games/${game.value.id}/accuse`, {
        method: 'POST',
        body: JSON.stringify({ suspect, weapon }),
      })
    } catch (cause) {
      error.value = playerError(cause, 'review the accusation')
    } finally {
      busy.value = false
    }
  }

  async function confirmAccusation(confirmed: boolean) {
    if (!game.value) return
    busy.value = true
    error.value = ''
    try {
      game.value = await apiFetch<MysteryState>(`/api/games/mystery/games/${game.value.id}/confirm`, {
        method: 'POST',
        body: JSON.stringify({ confirmed }),
      })
    } catch (cause) {
      error.value = playerError(cause, 'save your accusation decision')
    } finally {
      busy.value = false
    }
  }

  return {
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
  }
}
