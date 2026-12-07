<script setup lang="ts">
defineProps<{ walking: boolean; facingLeft: boolean }>()
</script>

<template>
  <span class="chef-walker" :class="{
    'chef-walker-moving': walking,
    'chef-walker-left': facingLeft,
  }" aria-hidden="true" />
</template>

<style scoped>
.chef-walker {
  --frame-size: clamp(48px, 6.7vw, 96px);
  display: block;
  width: var(--frame-size);
  height: var(--frame-size);
  translate: 0 -20%;
  background: url('/images/arcade/fridge-wars/player/chef-sprites.png') 0 0 / 800% 200% no-repeat;
  image-rendering: pixelated;
  filter: drop-shadow(0 2px 0 #20131eb3);
}

@media (prefers-reduced-motion: no-preference) {
  .chef-walker { animation: chef-idle 2.25s steps(1, end) infinite; }
  .chef-walker-moving { animation: chef-walk calc(var(--walk-tile-time, 120ms) * 4) steps(8, jump-none) infinite; }
}

.chef-walker-left {
  scale: -1 1;
}

@keyframes chef-idle {
  0%, 100% { background-position: 0 0; }
  43% { background-position: calc(-1 * var(--frame-size)) 0; }
  53% { background-position: calc(-2 * var(--frame-size)) 0; }
  76% { background-position: calc(-3 * var(--frame-size)) 0; }
}

@keyframes chef-walk {
  from { background-position: 0 100%; }
  to { background-position: calc(-7 * var(--frame-size)) 100%; }
}

</style>
