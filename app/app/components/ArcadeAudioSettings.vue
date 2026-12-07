<script setup lang="ts">
import type { AudioChannel } from '~/composables/useArcadeSound'

const { volume, setVolume, play } = useArcadeSound()
const channels = [
  { key: 'master', label: 'Master volume' },
  { key: 'music', label: 'Music volume' },
  { key: 'effects', label: 'Sound effects volume' },
] as const

function update(channel: AudioChannel, event: Event) {
  const control = event.currentTarget as HTMLInputElement
  setVolume(channel, control.valueAsNumber)
}
</script>

<template>
  <div class="card audio-settings">
    <h3>Audio</h3>
    <p class="muted">Changes apply immediately and are saved on this device. Set Master to 0% to mute everything.</p>
    <div v-for="channel in channels" :key="channel.key" class="audio-setting">
      <div class="audio-setting-label">
        <label :for="`volume-${channel.key}`">{{ channel.label }}</label>
        <span aria-hidden="true">{{ volume[channel.key] }}%</span>
      </div>
      <input
        :id="`volume-${channel.key}`" type="range" min="0" max="100" step="1"
        :value="volume[channel.key]" :aria-valuetext="`${volume[channel.key]} percent`"
        @input="update(channel.key, $event)" @change="channel.key === 'effects' && play('controlsOn')"
      />
    </div>
  </div>
</template>

<style scoped>
.audio-settings h3 { margin-block-start: 0; }
.audio-setting + .audio-setting { margin-block-start: 0.8rem; }
.audio-setting-label {
  display: flex;
  justify-content: space-between;
  gap: 1rem;
  font-weight: 600;
}
.audio-setting input {
  display: block;
  inline-size: 100%;
  min-block-size: 2.5rem;
  margin: 0;
  accent-color: var(--accent);
}
.audio-setting input:focus-visible { outline: 2px solid var(--accent); }
</style>
