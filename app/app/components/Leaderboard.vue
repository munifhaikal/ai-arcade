<script setup lang="ts">
import { apiFetch } from '~/composables/useApi'

interface LeaderboardEntry {
  rank: number
  username: string
  game_id: string
  primary_label: string
  primary_value: number
  secondary_label: string
  secondary_value: number
}

interface BoardResponse {
  game: string
  ranking_rule: string
  entries: LeaderboardEntry[]
  my_rank: LeaderboardEntry | null
}

const props = defineProps<{
  game: 'mystery' | 'kitchen' | 'quiz'
  refreshKey?: number
}>()

const board = ref<BoardResponse | null>(null)
const error = ref('')
const loading = ref(false)

async function loadBoard() {
  loading.value = true
  error.value = ''
  try {
    board.value = await apiFetch<BoardResponse>(`/api/leaderboard/${props.game}`)
    } catch (cause) {
      error.value = playerError(cause, 'load the Champion Board')
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.game, props.refreshKey],
  () => {
    loadBoard()
  },
)

onMounted(() => {
  loadBoard()
})
</script>

<template>
  <div class="card">
    <div class="row" style="justify-content: space-between; margin-bottom: 0.5rem">
      <h3 style="margin: 0">Leaderboard</h3>
      <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="loadBoard">
        Refresh
      </button>
    </div>
    <p v-if="board" class="muted" style="font-size: 0.85rem; margin-top: 0">
      {{ board.ranking_rule }}
    </p>

    <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>
    <p v-else-if="loading && !board" class="muted">Loading rankings...</p>

    <template v-else-if="board">
      <div v-if="board.entries.length" class="leaderboard-table">
      <table class="table">
        <thead>
          <tr>
            <th>#</th>
            <th>Player</th>
            <th>Game ID</th>
            <th>{{ board.entries[0]?.primary_label }}</th>
            <th>{{ board.entries[0]?.secondary_label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in board.entries" :key="row.game_id">
            <td>
              <img
                v-if="row.rank >= 1 && row.rank <= 3"
                :src="arcadeArt(`shared/icons/medal-${['gold', 'silver', 'bronze'][row.rank - 1]}`)"
                class="rank-medal"
                alt=""
              />
              {{ row.rank }}
            </td>
            <td>{{ row.username }}</td>
            <td class="muted">{{ row.game_id }}</td>
            <td><strong>{{ row.primary_value }}</strong></td>
            <td>{{ row.secondary_value }}</td>
          </tr>
        </tbody>
      </table>
      </div>
      <p v-else class="muted">No finished games recorded yet.</p>

      <div v-if="board.my_rank" class="alert alert-info" style="margin-top: 0.9rem; margin-bottom: 0">
        Your rank: <strong>#{{ board.my_rank.rank }}</strong> ({{ board.my_rank.username }} ·
        {{ board.my_rank.primary_label }}: {{ board.my_rank.primary_value }},
        {{ board.my_rank.secondary_label }}: {{ board.my_rank.secondary_value }})
      </div>
    </template>
  </div>
</template>
