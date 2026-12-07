<script setup lang="ts">
useHead({ title: 'Arcade' })

const route = useRoute()
const router = useRouter()
const { user, signOut } = useAuth()
const titles = Object.keys(arcadeGames) as ArcadeGame[]
const selected = useState<ArcadeGame>('arcade-cabinet', () => 'mystery')
const active = computed(() => arcadeGames[selected.value])
const view = computed(() => route.query.view === 'games' ? 'games' : route.query.view === 'help' ? 'help' : 'home')
const exiting = ref(false)
const exitError = ref('')
async function exitArcade() {
  exiting.value = true
  exitError.value = ''
  try {
    await signOut()
    await router.push('/login')
  } catch (error) {
    exitError.value = playerError(error, 'sign out')
  } finally {
    exiting.value = false
  }
}
</script>

<template>
  <div v-if="view === 'home'" class="arcade-world theme-amber">
    <ArcadeScene
      class="arcade-lobby"
      image="arcade-homepage"
      title="AI Arcade"
      lead="Solve a mystery, run the kitchen, or take on the quiz panel."
    >
      <template #eyebrow>
        <span v-if="user" class="scene-label">Welcome, {{ user.username }}</span>
      </template>
      <NuxtLink :to="{ query: { view: 'games' } }" class="btn arcade-play">
        <img :src="arcadeArt('shared/icons/token')" alt="" /> Play
      </NuxtLink>
      <NuxtLink :to="{ query: { view: 'help' } }" class="btn btn-secondary">How to play</NuxtLink>
      <NuxtLink to="/account" class="btn btn-secondary">Settings</NuxtLink>
      <button type="button" class="btn btn-secondary" :disabled="exiting" @click="exitArcade">
        {{ exiting ? 'Signing out…' : 'Exit' }}
      </button>
    </ArcadeScene>
    <p v-if="exitError" class="alert alert-error" role="alert">{{ exitError }}</p>
  </div>

  <div v-else-if="view === 'games'" class="arcade-world" :class="`theme-${active.theme}`">
    <ArcadeScene :image="`${active.art}/picker-panorama`" :title="active.title" :lead="active.rules" class="picker-scene">
      <template #eyebrow><span class="scene-label">{{ active.genre }}</span></template>
    </ArcadeScene>

    <fieldset class="cabinet-picker">
      <legend>Choose a game</legend>
      <div class="cabinet-grid">
        <label v-for="slug in titles" :key="slug" class="cabinet-card" :class="`theme-${arcadeGames[slug].theme}`">
          <img :src="arcadeArt(`${arcadeGames[slug].art}-card`)" alt="" />
          <span class="cabinet-caption">
            <strong>{{ arcadeGames[slug].title }}</strong>
            <span>{{ arcadeGames[slug].genre }}</span>
          </span>
          <input v-model="selected" type="radio" name="cabinet" :value="slug" class="cabinet-radio" />
        </label>
      </div>
    </fieldset>
    <div class="row picker-actions">
      <NuxtLink :to="`/games/${selected}`" class="btn">Let's play</NuxtLink>
      <NuxtLink :to="`/games/${selected}/leaderboard`" class="btn btn-secondary">Champion Board</NuxtLink>
      <NuxtLink to="/" class="btn btn-secondary">← Main menu</NuxtLink>
    </div>
  </div>

  <div v-else class="arcade-world theme-amber">
    <ArcadeScene image="shared/scenes/how-to-play-background" title="How to play">
      <NuxtLink :to="{ query: { view: 'games' } }" class="btn">Choose a game</NuxtLink>
      <NuxtLink to="/" class="btn btn-secondary">← Main menu</NuxtLink>
    </ArcadeScene>
    <div class="cabinet-grid how-to-grid">
      <article v-for="slug in titles" :key="slug" class="card" :class="`theme-${arcadeGames[slug].theme}`">
        <img :src="arcadeArt(`shared/icons/${slug}-emblem`)" alt="" width="52" height="52" />
        <h2>{{ arcadeGames[slug].title }}</h2>
        <p>{{ arcadeGames[slug].rules }}</p>
        <ol class="how-to-steps">
          <li v-for="step in arcadeGames[slug].steps" :key="step">{{ step }}</li>
        </ol>
        <NuxtLink :to="`/games/${slug}`" class="btn btn-secondary btn-sm">
          Play {{ arcadeGames[slug].title }}
        </NuxtLink>
      </article>
    </div>
  </div>
</template>

<style scoped>
.how-to-steps {
  padding-inline-start: 1.4rem;
  line-height: 1.5;
}

.how-to-steps li + li {
  margin-block-start: 0.55rem;
}
</style>
