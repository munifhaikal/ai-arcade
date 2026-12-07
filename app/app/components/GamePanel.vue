<script setup lang="ts">
defineProps<{ title: string }>()
const headingId = useId()
const panel = ref<HTMLDialogElement>()

function show() {
  if (panel.value && !panel.value.open) panel.value.showModal()
}

function close() {
  panel.value?.close()
}

defineExpose({ show, close })
</script>

<template>
  <dialog ref="panel" class="game-panel" :aria-labelledby="headingId">
    <header class="game-panel-header">
      <h2 :id="headingId">{{ title }}</h2>
      <button type="button" class="btn btn-secondary" @click="close">Close</button>
    </header>
    <slot />
  </dialog>
</template>
