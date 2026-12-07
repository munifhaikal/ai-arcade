<script setup lang="ts">
defineProps<{ stride?: boolean; facingLeft?: boolean }>()
</script>

<template>
  <span class="pixel-walker" :class="{ 'walker-stride': stride, 'walker-left': facingLeft }" aria-hidden="true">
    <i class="walker-head" />
    <i class="walker-coat" />
    <i class="walker-boot first" />
    <i class="walker-boot second" />
  </span>
</template>
