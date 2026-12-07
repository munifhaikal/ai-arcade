<script setup lang="ts">
useHead({ title: 'Reset Password' })

const { resetPassword } = useAuth()
const router = useRouter()

const code = ref('')
const newPassword = ref('')
const passwordAgain = ref('')
const busy = ref(false)
const error = ref('')
const success = ref('')

const ruleLength = computed(() => newPassword.value.length >= 10 && newPassword.value.length <= 256)
const ruleMatches = computed(
  () => newPassword.value.length > 0 && newPassword.value === passwordAgain.value,
)

async function submit() {
  busy.value = true
  error.value = ''
  success.value = ''
  try {
    const res = await resetPassword(code.value, newPassword.value, passwordAgain.value)
    success.value = res.message
    setTimeout(() => router.push('/login'), 1200)
  } catch (cause) {
    error.value = playerError(cause, 'reset your password')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div style="max-width: 460px; margin: 2rem auto">
    <div class="card">
      <h1>Reset password</h1>
      <p class="muted">Paste the single-use reset code from your email and choose a new password.</p>

      <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>
      <div v-if="success" class="alert alert-success">{{ success }}</div>

      <form @submit.prevent="submit">
        <div class="field">
          <label for="reset-code">One-time reset code</label>
          <input id="reset-code" v-model="code" type="text" class="input" required />
        </div>
        <div class="field">
          <label for="new-password">New password</label>
          <input
            id="new-password"
            v-model="newPassword"
            type="password"
            class="input"
            required
            autocomplete="new-password"
          />
        </div>
        <div class="field">
          <label for="confirm-password">Type new password again</label>
          <input
            id="confirm-password"
            v-model="passwordAgain"
            type="password"
            class="input"
            required
            autocomplete="new-password"
          />
        </div>
        <ul class="rule-list">
          <li :class="{ met: ruleLength }">{{ ruleLength ? '✓' : '○' }} 10 to 256 characters</li>
          <li :class="{ met: ruleMatches }">{{ ruleMatches ? '✓' : '○' }} Matches confirmation</li>
        </ul>
        <button type="submit" class="btn" style="width: 100%" :disabled="busy">
          {{ busy ? 'Resetting...' : 'Reset password' }}
        </button>
      </form>

      <div style="margin-top: 1rem; font-size: 0.9rem">
        <NuxtLink to="/login">Back to sign in</NuxtLink>
      </div>
    </div>
  </div>
</template>
