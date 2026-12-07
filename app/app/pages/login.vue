<script setup lang="ts">
useHead({ title: 'Sign In' })

const { signIn, register } = useAuth()
const router = useRouter()
const route = useRoute()

const mode = ref<'login' | 'register'>('login')
const email = ref('')
const username = ref('')
const password = ref('')
const passwordAgain = ref('')
const busy = ref(false)
const error = ref('')
const heading = useTemplateRef<HTMLHeadingElement>('heading')

const COMMON = new Set([
  'password123',
  'password1234',
  '1234567890',
  '123456789012',
  'qwertyuiop',
  'letmein123',
  'welcome123',
  'iloveyou123',
  'admin12345',
  'football123',
])

const ruleLength = computed(() => password.value.length >= 10 && password.value.length <= 256)
const ruleNotCommon = computed(() => !COMMON.has(password.value.trim().toLowerCase()))
const ruleNotIdentity = computed(() => {
  const pw = password.value.trim().toLowerCase()
  if (!pw) return true
  return pw !== email.value.trim().toLowerCase() && pw !== username.value.trim().toLowerCase()
})
const ruleMatches = computed(() => password.value.length > 0 && password.value === passwordAgain.value)
const rulesMet = computed(
  () => ruleLength.value && ruleNotCommon.value && ruleNotIdentity.value && ruleMatches.value,
)

async function switchMode() {
  mode.value = mode.value === 'login' ? 'register' : 'login'
  error.value = ''
  await nextTick()
  heading.value?.focus()
}

async function submit() {
  error.value = ''
  busy.value = true
  try {
    if (mode.value === 'login') {
      await signIn(email.value, password.value)
    } else {
      await register(email.value, username.value, password.value, passwordAgain.value)
    }
    await router.replace(quizResumeRoute(route.query.resumeQuiz) ?? '/')
  } catch (cause) {
    error.value = playerError(cause, mode.value === 'login' ? 'sign in' : 'create your account')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="arcade-world theme-amber login-scene" :class="{ 'login-compact': mode === 'login' }">
    <img class="scene-art login-art" :src="arcadeArt('arcade-homepage')" alt="" fetchpriority="high" />
    <div class="card login-card">
      <h1 ref="heading" tabindex="-1">{{ mode === 'login' ? 'Sign in to AI Arcade' : 'Create an account' }}</h1>

      <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>
      <p v-else-if="quizResumeRoute(route.query.resumeQuiz)" class="muted">
        Sign in to return to Quiz Showdown.
      </p>

      <form @submit.prevent="submit">
        <p v-if="mode === 'register'" class="muted" id="password-rules">
          Use 10–256 characters and choose a unique password.
        </p>
        <div class="field">
          <label for="email">Email</label>
          <input id="email" v-model="email" name="email" type="email" class="input" required
            :autocomplete="mode === 'login' ? 'username' : 'email'" />
        </div>

        <div v-if="mode === 'register'" class="field">
          <label for="username">Username (3–20 letters, numbers, or _)</label>
          <input
            id="username"
            v-model="username"
            name="username"
            type="text"
            class="input"
            required
            autocomplete="username"
          />
        </div>

        <div class="field">
          <label for="password">Password</label>
          <input
            id="password"
            v-model="password"
            name="password"
            type="password"
            class="input"
            required
            :aria-describedby="mode === 'register' ? 'password-rules' : undefined"
            :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
          />
        </div>

        <template v-if="mode === 'register'">
          <div class="field">
            <label for="password_again">Type password again</label>
            <input
              id="password_again"
              v-model="passwordAgain"
              name="password_again"
              type="password"
              class="input"
              required
              autocomplete="new-password"
            />
          </div>

          <ul class="rule-list">
            <li :class="{ met: ruleLength }">
              {{ ruleLength ? '✓' : '○' }} 10 to 256 characters
            </li>
            <li :class="{ met: ruleNotCommon }">
              {{ ruleNotCommon ? '✓' : '○' }} Not on the common-password list
            </li>
            <li :class="{ met: ruleNotIdentity }">
              {{ ruleNotIdentity ? '✓' : '○' }} Different from your email and username
            </li>
            <li :class="{ met: ruleMatches }">
              {{ ruleMatches ? '✓' : '○' }} Matches the confirmation box
            </li>
          </ul>
          <p v-if="rulesMet" class="pill pill-ok" style="margin-bottom: 0.9rem">
            Meets the password rules
          </p>
        </template>

        <div class="login-buttons">
          <button type="submit" class="btn" :disabled="busy">
            {{ busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account' }}
          </button>
          <button type="button" class="btn btn-secondary" :disabled="busy" @click="switchMode">
            {{ mode === 'login' ? 'Sign up' : 'Back to sign in' }}
          </button>
        </div>
      </form>

      <div v-if="mode === 'login'" class="login-recovery">
        <NuxtLink to="/forgot-password">Forgot password?</NuxtLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-scene {
  min-height: clamp(31rem, 49vw, 48rem);
  padding: clamp(1rem, 4vw, 3.5rem);
  background: #11132d;
}
.login-scene.login-compact {
  flex: 1;
  min-height: 0;
  margin-block-end: 0;
  padding-block: clamp(0.75rem, 3dvh, 2rem);
}
.login-scene::after {
  background: linear-gradient(90deg, #100d1873, transparent 55%);
}
.login-art { object-fit: contain; object-position: center; }
.login-card {
  inline-size: min(100%, 24rem);
  background: #1a1526f5;
}
.login-card h1 {
  margin: 0 0 1.35rem;
  font: 700 clamp(1.2rem, 2.4vw, 1.55rem)/1.2 var(--display-face);
}
.login-buttons { display: grid; gap: 0.65rem; margin-block-start: 1rem; }
.login-recovery { margin-block-start: 1rem; text-align: center; }

@media (max-width: 700px) {
  .login-scene { min-height: 0; padding: 0; gap: 0.8rem; }
  .login-scene::after { content: none; }
  .login-art { position: static; height: auto; z-index: auto; }
  .login-card { inline-size: min(calc(100% - 1.5rem), 24rem); margin: 0 auto 0.75rem; }
  .login-scene.login-compact {
    grid-template-rows: auto 1fr;
    padding: 0;
    gap: 0.5rem;
  }
  .login-compact .login-art { max-block-size: min(23dvh, 13rem); }
  .login-compact .login-card { padding: 0.9rem 1rem; }
  .login-compact .login-card h1 { margin-block-end: 0.85rem; }
  .login-compact .login-buttons { margin-block-start: 0.75rem; }
  .login-compact .login-recovery { margin-block-start: 0.75rem; }
}

@media (max-width: 700px) and (max-height: 610px) {
  .login-compact .login-art { max-block-size: 16dvh; }
}
</style>
