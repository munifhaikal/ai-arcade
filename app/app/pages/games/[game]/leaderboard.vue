<script setup lang="ts">
const route = useRoute()

const rawSlug = computed(() => String(route.params.game || 'mystery').toLowerCase())
const validGame = computed<'mystery' | 'kitchen' | 'quiz'>(() => {
  if (rawSlug.value === 'kitchen' || rawSlug.value === 'quiz') return rawSlug.value
  return 'mystery'
})

const cabinet = computed(() => arcadeGames[validGame.value])

useHead(() => ({ title: `${cabinet.value.title} Leaderboard` }))
</script>

<template>
  <div class="arcade-world" :class="`theme-${cabinet.theme}`">
    <ArcadeScene :image="cabinet.board" title="Champion Board">
      <template #eyebrow><span class="scene-label">{{ cabinet.title }}</span></template>
      <NuxtLink :to="`/games/${validGame}`" class="btn btn-sm">Play {{ cabinet.title }}</NuxtLink>
      <NuxtLink to="/?view=games" class="btn btn-secondary btn-sm">← Back to games</NuxtLink>
    </ArcadeScene>

    <Leaderboard :game="validGame" />
  </div>
</template>
