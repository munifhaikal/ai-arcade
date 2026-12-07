<script setup lang="ts">
import type { ArcadeGame } from '~/utils/arcadeGames'

const { game } = defineProps<{ game: ArcadeGame }>()
const guide = computed(() => arcadeGames[game])
const panel = useTemplateRef<{ show: () => void }>('panel')
const { play } = useArcadeSound()

function openGuide() {
  void play('panel')
  panel.value?.show()
}
</script>

<template>
  <button type="button" class="btn btn-secondary btn-sm" @click="openGuide">How to play</button>
  <GamePanel ref="panel" :title="`How to play ${guide.title}`">
    <p>{{ guide.rules }}</p>
    <ol class="game-guide-steps">
      <li v-for="step in guide.steps" :key="step">{{ step }}</li>
    </ol>
  </GamePanel>
</template>

<style scoped>
.game-guide-steps {
  padding-inline-start: 1.4rem;
  line-height: 1.55;
}

.game-guide-steps li + li {
  margin-block-start: 0.65rem;
}
</style>
