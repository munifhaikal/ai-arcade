<script setup lang="ts">
const router = useRouter()
const route = useRoute()
const fromSettings = computed(() => route.query.from === 'settings')
const keyOnly = computed(() => fromSettings.value && route.query.section !== 'email')
useHead({ title: computed(() => keyOnly.value ? 'AI provider and API key' : 'Player setup') })

interface SetupStatus {
  player_mode: boolean
  configured: boolean
  provider: string
  model: string
  base_url?: string
  has_api_key: boolean
  reset_email_enabled: boolean
  smtp_host: string
  smtp_port: string
  smtp_from: string
  data_dir: string
}

const provider = ref('openai')
const model = ref('gpt-4o-mini')
const apiKey = ref('')
const baseUrl = ref('')

const enableEmailReset = ref(false)
const smtpHost = ref('smtp.gmail.com')
const smtpPort = ref('587')
const smtpUser = ref('')
const smtpPass = ref('')
const smtpFrom = ref('')

const statusInfo = ref<SetupStatus | null>(null)
const testResult = ref<{ ok: boolean; message: string } | null>(null)
const busy = ref(false)
const errorMsg = ref('')
const savedKeyMatches = computed(() => {
  const saved = statusInfo.value
  return Boolean(saved?.has_api_key && provider.value === saved.provider
    && baseUrl.value.trim().replace(/\/+$/, '') === (saved.base_url ?? '').trim().replace(/\/+$/, ''))
})

onMounted(async () => {
  try {
    const info = await apiFetch<SetupStatus>('/api/setup/status')
    statusInfo.value = info
    if (!info.player_mode) {
      await router.replace('/login')
      return
    }
    if (info.provider) provider.value = info.provider
    if (info.model) model.value = info.model
    if (info.base_url) baseUrl.value = info.base_url
    if (info.reset_email_enabled) {
      enableEmailReset.value = true
      smtpHost.value = info.smtp_host || 'smtp.gmail.com'
      smtpPort.value = info.smtp_port || '587'
      smtpFrom.value = info.smtp_from || ''
    }
  } catch (cause) {
    errorMsg.value = playerError(cause, 'load your setup settings')
  }
})

watch(provider, (next) => {
  testResult.value = null
  apiKey.value = ''
  baseUrl.value = ''
  if (next === 'fake') {
    model.value = 'fake'
  } else if (next === 'google' && (!model.value || model.value === 'fake' || model.value === 'gpt-4o-mini')) {
    model.value = 'gemini-2.5-flash'
  } else if (next === 'openai' && (!model.value || model.value === 'fake' || model.value === 'gemini-2.5-flash')) {
    model.value = 'gpt-4o-mini'
  }
}, { flush: 'sync' })

async function handleTestKey() {
  errorMsg.value = ''
  testResult.value = null
  busy.value = true
  try {
    const res = await apiFetch<{ ok: boolean; message: string }>('/api/setup/test-key', {
      method: 'POST',
      body: JSON.stringify({
        provider: provider.value,
        model: model.value,
        api_key: apiKey.value,
        base_url: baseUrl.value,
      }),
    })
    testResult.value = res
  } catch (cause) {
    testResult.value = { ok: false, message: playerError(cause, 'test your API key') }
  } finally {
    busy.value = false
  }
}

async function handleSave() {
  errorMsg.value = ''
  busy.value = true
  try {
    await apiFetch('/api/setup/save', {
      method: 'POST',
      body: JSON.stringify({
        provider: provider.value,
        model: model.value,
        api_key: apiKey.value,
        base_url: baseUrl.value,
        ...(!keyOnly.value ? {
          smtp_host: enableEmailReset.value ? smtpHost.value : '',
          smtp_port: enableEmailReset.value ? smtpPort.value : '587',
          smtp_user: enableEmailReset.value ? smtpUser.value : '',
          smtp_pass: enableEmailReset.value ? smtpPass.value : '',
          smtp_from: enableEmailReset.value ? (smtpFrom.value || smtpUser.value) : '',
        } : {}),
      }),
    })
    apiKey.value = ''
    await router.push(fromSettings.value ? '/account#game-settings' : '/login')
  } catch (cause) {
    errorMsg.value = playerError(cause, 'save your setup settings')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div style="max-width: 640px; margin: 1.5rem auto">
    <div class="card">
      <h1 style="margin-top: 0">{{ keyOnly ? 'AI provider and API key' : fromSettings ? 'Player setup' : 'AI Arcade — First-Run Setup' }}</h1>
      <p v-if="keyOnly" class="muted">Paste a new key, test it, and save. Your key stays on this computer.</p>
      <p v-else class="muted">
        Configure your model provider before playing. Settings and player data stay strictly on your own computer
        <span v-if="statusInfo?.data_dir">({{ statusInfo.data_dir }})</span>.
      </p>

      <div v-if="errorMsg" class="alert alert-error" role="alert">{{ errorMsg }}</div>
      <div
        v-if="testResult"
        :class="['alert', testResult.ok ? 'alert-ok' : 'alert-error']"
        :role="testResult.ok ? 'status' : 'alert'"
      >
        {{ testResult.message }}
      </div>

      <form @submit.prevent="handleSave">
        <div class="field">
          <label for="setup-provider">Model provider</label>
          <select id="setup-provider" v-model="provider" class="input">
            <option value="openai">OpenAI</option>
            <option value="google">Google Gemini</option>
            <option value="openai-compatible">Other OpenAI-compatible provider</option>
            <option value="fake">Practice mode (offline fake replies, no API key)</option>
          </select>
        </div>

        <template v-if="provider !== 'fake'">
          <div class="field">
            <label for="setup-model">Model name</label>
            <input id="setup-model" v-model="model" type="text" class="input" required />
          </div>

          <div class="field">
            <label for="setup-key">API key</label>
            <input
              id="setup-key"
              v-model="apiKey"
              type="password"
              class="input"
              :placeholder="savedKeyMatches ? 'Leave blank to keep your saved key' : 'Paste your API key'"
              :required="!savedKeyMatches"
              autocomplete="off"
              spellcheck="false"
            />
          </div>

          <div class="field">
            <label for="setup-baseurl">Custom base URL (optional)</label>
            <input
              id="setup-baseurl"
              v-model="baseUrl"
              type="url"
              :required="provider === 'openai-compatible'"
              class="input"
              placeholder="Leave blank for official provider API"
            />
          </div>
        </template>

        <div v-if="!keyOnly" style="border-top: 1px solid #e2e8f0; margin: 1.25rem 0; padding-top: 1rem">
          <label class="row" style="gap: 0.5rem; cursor: pointer">
            <input v-model="enableEmailReset" type="checkbox" />
            <span><strong>Optional:</strong> Configure email for "Forgot password" recovery</span>
          </label>
          <p class="muted" style="font-size: 0.88rem; margin: 0.35rem 0 0">
            Leave unchecked if you do not need password-reset emails (the login page will display "Password reset is off").
          </p>

          <div v-if="enableEmailReset" style="margin-top: 0.9rem">
            <div class="row">
              <div class="field" style="flex: 2">
                <label for="smtp-host">SMTP host</label>
                <input id="smtp-host" v-model="smtpHost" type="text" class="input" required />
              </div>
              <div class="field" style="flex: 1">
                <label for="smtp-port">Port</label>
                <input id="smtp-port" v-model="smtpPort" type="text" class="input" required />
              </div>
            </div>
            <div class="field">
              <label for="smtp-user">Email / SMTP username</label>
              <input id="smtp-user" v-model="smtpUser" type="email" class="input" required />
            </div>
            <div class="field">
              <label for="smtp-pass">App password</label>
              <input id="smtp-pass" v-model="smtpPass" type="password" class="input" required />
            </div>
            <div class="field">
              <label for="smtp-from">Sender address (optional)</label>
              <input id="smtp-from" v-model="smtpFrom" type="email" class="input" placeholder="Defaults to SMTP username" />
            </div>
          </div>
        </div>

        <div class="row">
          <button type="button" class="btn btn-secondary" :disabled="busy || (provider !== 'fake' && !apiKey.trim())" @click="handleTestKey">
            Test key
          </button>
          <button type="submit" class="btn" :disabled="busy">
            {{ busy ? 'Saving…' : fromSettings ? 'Save settings' : 'Save & Continue' }}
          </button>
          <NuxtLink v-if="fromSettings" to="/account#game-settings" class="btn btn-secondary">Back to Settings</NuxtLink>
        </div>
      </form>
    </div>
  </div>
</template>
