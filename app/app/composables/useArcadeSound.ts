import { arcadeSoundEffects, type ArcadeSound } from '~/utils/arcadeSoundEffects'

const preferenceKey = 'arcade-audio-volume'
const defaultVolume = { master: 100, music: 35, effects: 100 }
type Volume = typeof defaultVolume
export type AudioChannel = keyof Volume
type MusicScene = 'lobby' | 'mansion' | 'kitchen' | 'quiz'
const effectsLevel = 0.26
const musicLevel = 0.32
let context: AudioContext | undefined
let master: GainNode | undefined
let effects: GainNode | undefined
let music: GainNode | undefined
let player: HTMLAudioElement | undefined
let currentScene: MusicScene | null = null
let noise: AudioBuffer | undefined
const lastPlayed = new Map<ArcadeSound, number>()

function audioEngine(volume: Volume): { audio: AudioContext; output: GainNode } | undefined {
  if (context && effects && context.state !== 'closed') return { audio: context, output: effects }
  if (!window.AudioContext || navigator.userActivation?.isActive === false) return
  context = new AudioContext()
  master = context.createGain()
  effects = context.createGain()
  music = context.createGain()
  master.gain.value = volume.master / 100
  effects.gain.value = effectsLevel * volume.effects / 100
  music.gain.value = musicLevel * volume.music / 100
  effects.connect(master)
  music.connect(master)
  master.connect(context.destination)
  player = undefined
  noise = undefined
  return { audio: context, output: effects }
}

function noiseBuffer(audio: AudioContext) {
  if (noise) return noise
  noise = audio.createBuffer(1, audio.sampleRate, audio.sampleRate)
  const samples = noise.getChannelData(0)
  for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1
  return noise
}

export function useArcadeSound() {
  const volume = useState<Volume>('arcade-volume', () => ({ ...defaultVolume }))

  function restoreVolume() {
    try {
      const stored = localStorage.getItem(preferenceKey)
      if (!stored) {
        if (localStorage.getItem('arcade-muted-sound-effects') === 'true') volume.value.master = 0
        return
      }
      const parsed = JSON.parse(stored) as Partial<Volume> | null
      for (const channel of ['master', 'music', 'effects'] as const) {
        const value = parsed?.[channel]
        if (typeof value === 'number' && Number.isFinite(value)) {
          volume.value[channel] = Math.round(Math.min(100, Math.max(0, value)))
        }
      }
    } catch { /* Storage is optional. */ }
  }

  function setVolume(channel: AudioChannel, value: number) {
    if (!Number.isFinite(value)) return
    volume.value[channel] = Math.round(Math.min(100, Math.max(0, value)))
    try { localStorage.setItem(preferenceKey, JSON.stringify(volume.value)) } catch { /* Storage is optional. */ }
    if (context && context.state !== 'closed') {
      const time = context.currentTime
      master?.gain.setTargetAtTime(volume.value.master / 100, time, 0.015)
      effects?.gain.setTargetAtTime(effectsLevel * volume.value.effects / 100, time, 0.015)
      music?.gain.setTargetAtTime(musicLevel * volume.value.music / 100, time, 0.015)
    }
    if (channel !== 'effects') syncMusic(currentScene)
  }

  function syncMusic(scene: MusicScene | null) {
    if (import.meta.server) return
    currentScene = scene
    if (!scene || document.hidden || !volume.value.master || !volume.value.music) {
      player?.pause()
      return
    }
    try {
      const engine = audioEngine(volume.value)
      if (!engine || !music) return
      if (!player) {
        const element = new Audio()
        engine.audio.createMediaElementSource(element).connect(music)
        element.loop = true
        player = element
      }
      const path = `/audio/${scene}.wav`
      const changed = player.getAttribute('src') !== path
      if (changed) player.src = path
      if (engine.audio.state !== 'running' && navigator.userActivation?.isActive !== false) {
        void engine.audio.resume().catch(() => {})
      }
      if (changed || player.paused) void player.play().catch(() => {})
    } catch {
      // Unavailable audio does not affect the rest of the arcade.
    }
  }

  async function play(effect: ArcadeSound, delay = 0) {
    if (import.meta.server || !volume.value.master || !volume.value.effects || document.hidden) return
    try {
      const engine = audioEngine(volume.value)
      if (!engine) return
      const { audio, output } = engine
      if (audio.state !== 'running') {
        if (navigator.userActivation?.isActive === false) return
        const beforeResume = performance.now()
        await audio.resume()
        if (performance.now() - beforeResume > 350 || !volume.value.master || !volume.value.effects || document.hidden) return
      }
      const now = audio.currentTime
      if (now - (lastPlayed.get(effect) ?? -Infinity) < (effect === 'kitchenStep' ? 0.17 : 0.06)) return
      lastPlayed.set(effect, now)

      const start = now + 0.008 + delay
      for (const tone of arcadeSoundEffects[effect]) {
        const at = start + ('at' in tone ? tone.at ?? 0 : 0)
        const end = at + tone.duration
        const envelope = audio.createGain()
        envelope.gain.setValueAtTime(0.001, at)
        envelope.gain.exponentialRampToValueAtTime('level' in tone ? tone.level ?? 0.33 : 0.33, at + 0.012)
        envelope.gain.exponentialRampToValueAtTime(0.001, end)
        envelope.connect(output)

        let source: AudioScheduledSourceNode
        let filter: BiquadFilterNode | undefined
        const shape = 'shape' in tone ? tone.shape : undefined
        if (shape === 'noise') {
          const buffer = audio.createBufferSource()
          buffer.buffer = noiseBuffer(audio)
          filter = audio.createBiquadFilter()
          filter.type = 'bandpass'
          filter.frequency.value = effect === 'kitchenStep' ? tone.frequency * (0.8 + Math.random() * 0.4) : tone.frequency
          buffer.connect(filter)
          filter.connect(envelope)
          source = buffer
        } else {
          const oscillator = audio.createOscillator()
          oscillator.type = shape ?? 'triangle'
          oscillator.frequency.setValueAtTime(tone.frequency, at)
          if ('end' in tone && tone.end) oscillator.frequency.exponentialRampToValueAtTime(tone.end, end)
          oscillator.connect(envelope)
          source = oscillator
        }
        source.onended = () => {
          source.disconnect()
          filter?.disconnect()
          envelope.disconnect()
        }
        source.start(at)
        source.stop(end + 0.01)
      }
    } catch {
      // Audio availability must not interfere with gameplay.
    }
  }

  return { volume: readonly(volume), restoreVolume, setVolume, syncMusic, play }
}
