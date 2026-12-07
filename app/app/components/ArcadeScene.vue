<script setup lang="ts">
defineProps<{
  image: string
  title: string
  lead?: string
}>()
</script>

<template>
  <header class="arcade-scene">
    <Transition name="scene-fade">
      <img :key="image" :src="arcadeArt(image)" class="scene-art" alt="" fetchpriority="high" />
    </Transition>
    <div class="scene-copy">
      <slot name="eyebrow" />
      <h1>{{ title }}</h1>
      <p v-if="lead">{{ lead }}</p>
      <div v-if="$slots.default" class="row scene-actions"><slot /></div>
    </div>
  </header>
</template>
