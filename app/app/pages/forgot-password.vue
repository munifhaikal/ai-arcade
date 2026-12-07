<script setup lang="ts">
useHead({ title: 'Forgot Password' })

const { forgotPassword } = useAuth()
const email = ref('')
const busy = ref(false)
const message = ref('')
const resetEnabled = ref(true)
const error = ref('')

async function submit() {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const res = await forgotPassword(email.value)
    resetEnabled.value = res.reset_enabled
    message.value = res.reset_enabled
      ? res.message
      : 'Password reset is off because local email delivery is not configured.'
  } catch (cause) {
    error.value = playerError(cause, 'request a password reset')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div style="max-width: 460px; margin: 2rem auto">
    <div class="card">
      <h1>Forgot password</h1>
      <p class="muted">
        Enter your email address to receive a single-use reset code (valid for 30 minutes).
      </p>

      <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>
      <div v-if="message" :class="['alert', resetEnabled ? 'alert-success' : 'alert-info']">
        {{ message }}
      </div>

      <form @submit.prevent="submit">
        <div class="field">
          <label for="forgot-email">Email</label>
          <input id="forgot-email" v-model="email" type="email" class="input" required />
        </div>
        <button type="submit" class="btn" style="width: 100%" :disabled="busy">
          {{ busy ? 'Sending...' : 'Send reset code' }}
        </button>
      </form>

      <div class="row" style="margin-top: 1rem; justify-content: space-between; font-size: 0.9rem">
        <NuxtLink to="/reset-password">Already have a code?</NuxtLink>
        <NuxtLink to="/login">Back to sign in</NuxtLink>
      </div>
    </div>
  </div>
</template>
