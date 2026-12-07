<script setup lang="ts">
const { user, signOut } = useAuth()
const router = useRouter()
const route = useRoute()
const sound = useArcadeSound()
const playerMode = ref(false)
const signOutError = ref('')
const signingOut = ref(false)

const musicScene = computed(() => {
  if (route.path === '/login') return 'lobby'
  if (!user.value || ['/setup', '/forgot-password', '/reset-password'].includes(route.path)) return null
  if (route.path === '/games/mystery') return 'mansion'
  if (route.path === '/games/kitchen') return 'kitchen'
  if (route.path === '/games/quiz') return 'quiz'
  return 'lobby'
})

function updateMusic() {
  sound.syncMusic(musicScene.value)
}

watch(musicScene, updateMusic)

onMounted(async () => {
  sound.restoreVolume()
  window.addEventListener('click', updateMusic, true)
  window.addEventListener('keydown', updateMusic, true)
  document.addEventListener('visibilitychange', updateMusic)
  try {
    const status = await apiFetch<{ player_mode: boolean }>('/api/setup/status')
    playerMode.value = Boolean(status.player_mode)
  } catch {
    playerMode.value = false
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('click', updateMusic, true)
  window.removeEventListener('keydown', updateMusic, true)
  document.removeEventListener('visibilitychange', updateMusic)
  sound.syncMusic(null)
})

async function handleSignOut() {
  signingOut.value = true
  signOutError.value = ''
  try {
    await signOut()
    await router.push('/login')
  } catch (cause) {
    signOutError.value = playerError(cause, 'sign out')
  } finally {
    signingOut.value = false
  }
}
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="topbar-inner">
        <NuxtLink to="/" class="brand"><span class="brand-lamp" aria-hidden="true" /> AI Arcade</NuxtLink>
        <nav class="nav-links">
          <template v-if="user">
            <NuxtLink to="/?view=games" class="btn btn-secondary btn-sm">Games</NuxtLink>
            <NuxtLink to="/account" class="btn btn-secondary btn-sm">Settings</NuxtLink>
            <span class="user-pill">
              <strong>{{ user.username }}</strong> · {{ user.game_id }}
            </span>
            <button type="button" class="btn btn-secondary btn-sm" :disabled="signingOut" @click="handleSignOut">
              Sign out
            </button>
          </template>
          <template v-else>
            <NuxtLink v-if="playerMode" to="/setup" class="btn btn-secondary btn-sm">Setup</NuxtLink>
          </template>
        </nav>
      </div>
    </header>
    <main class="container">
      <p v-if="signOutError" class="alert alert-error" role="alert">{{ signOutError }}</p>
      <slot />
    </main>
  </div>
</template>
