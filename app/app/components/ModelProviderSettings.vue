<script setup lang="ts">
interface ProviderOption {
  id: 'openai' | 'google'
  label: string
  model: string
}

type Provider = 'default' | ProviderOption['id']

interface Preferences {
  provider: Provider
  default_label: string
  options: ProviderOption[]
}

const endpoint = '/api/account/model-provider'
const preferences = shallowRef<Preferences | null>(null)
const choice = shallowRef<Provider>('default')
const saving = shallowRef(false)
const error = shallowRef('')
const feedback = shallowRef('')
const playerSetup = shallowRef<{ provider: string; model: string; has_api_key: boolean } | null>(null)

onMounted(async () => {
  try {
    const status = await apiFetch<{ player_mode: boolean; provider: string; model: string; has_api_key: boolean }>('/api/setup/status')
    if (status.player_mode) {
      playerSetup.value = status
      return
    }
    preferences.value = await apiFetch<Preferences>(endpoint)
    choice.value = preferences.value.provider
  } catch (cause) {
    error.value = playerError(cause, 'load model provider settings')
  }
})

async function save() {
  error.value = ''
  feedback.value = ''
  saving.value = true
  try {
    preferences.value = await apiFetch<Preferences>(endpoint, {
      method: 'PATCH',
      body: JSON.stringify({ provider: choice.value }),
    })
    choice.value = preferences.value.provider
    feedback.value = 'Provider saved for your account.'
  } catch (cause) {
    error.value = playerError(cause, 'save your model provider')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div v-if="playerSetup" class="card">
    <h3>AI provider and API key</h3>
    <p v-if="playerSetup.provider === 'fake'" class="muted">Practice mode is active.</p>
    <p v-else class="muted">{{ playerSetup.model || 'Choose a model' }} · {{ playerSetup.has_api_key ? 'API key saved' : 'API key needed' }}</p>
    <div class="row">
      <NuxtLink to="/setup?from=settings" class="btn btn-secondary">Manage AI provider and key</NuxtLink>
      <NuxtLink to="/setup?from=settings&amp;section=email" class="btn btn-secondary">Manage recovery email</NuxtLink>
    </div>
  </div>
  <section v-else-if="preferences?.options.length || error" class="card">
    <form v-if="preferences?.options.length" @submit.prevent="save" @change="feedback = ''; error = ''">
      <fieldset :disabled="saving" aria-describedby="provider-help">
        <legend>AI model provider</legend>
        <p id="provider-help" class="muted">
          Choose which AI your games use. This server reads provider API keys from its `.env` file.
        </p>

        <label class="provider-option">
          <input v-model="choice" type="radio" name="provider" value="default" />
          <span>Arcade default <small class="muted">· {{ preferences.default_label }}</small></span>
        </label>
        <label v-for="option in preferences.options" :key="option.id" class="provider-option">
          <input v-model="choice" type="radio" name="provider" :value="option.id" :disabled="!option.model" />
          <span>
            {{ option.label }}
            <small class="muted">· {{ option.model || 'Setup required in .env' }}</small>
          </span>
        </label>
      </fieldset>
      <button class="btn" type="submit" :disabled="saving">
        {{ saving ? 'Saving…' : 'Save provider' }}
      </button>
    </form>
    <p v-if="error" class="alert alert-error" role="alert">{{ error }}</p>
    <p v-if="feedback" role="status">{{ feedback }}</p>
  </section>
</template>

<style scoped>
fieldset {
  border: 0;
  padding: 0;
  margin: 0 0 .75rem;
  min-inline-size: 0;
}

legend {
  padding: 0;
  font-size: 1.25rem;
  font-weight: 700;
}

.provider-option {
  display: flex;
  align-items: center;
  gap: .65rem;
  min-height: 3rem;
}

.provider-option input {
  margin: 0;
}
</style>
