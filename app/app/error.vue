<script setup lang="ts">
import type { NuxtError } from '#app'

const props = defineProps<{ error: NuxtError }>()
const pageMissing = computed(() => props.error.statusCode === 404)
</script>

<template>
  <main class="container">
    <section class="card" role="alert">
      <h1>{{ pageMissing ? 'Page not found' : 'Could not open this page' }}</h1>
      <p>{{ pageMissing ? 'This page may have moved. Return to the arcade to choose a game.' : 'Something went wrong while loading the arcade. Return to the arcade and try again.' }}</p>
      <button type="button" class="btn" @click="clearError({ redirect: '/' })">Return to arcade</button>
    </section>
  </main>
</template>
